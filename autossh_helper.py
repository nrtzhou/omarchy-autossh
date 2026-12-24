#!/usr/bin/env python3
"""Helper for the nrtzhou.autossh Omarchy plugin.

QML calls this script with a single command and reads one JSON object from
stdout. System commands are always invoked as argv lists, never through a
shell.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

COMMAND_TIMEOUT = 5.0


def _load_model():
    path = Path(__file__).resolve().parent / "autossh_model.py"
    spec = importlib.util.spec_from_file_location("autossh_model", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m = _load_model()


def run(args, timeout=COMMAND_TIMEOUT):
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL
        )
    except FileNotFoundError:
        raise m.HelperError(f"{args[0]} is not installed")
    except subprocess.TimeoutExpired:
        raise m.HelperError(f"{args[0]} timed out")
    except OSError as exc:
        raise m.HelperError(f"{args[0]} failed: {exc.strerror or exc}")


def systemctl(*args, timeout=COMMAND_TIMEOUT):
    return run(["systemctl", "--user", *args], timeout=timeout)


def systemctl_ok(*args, timeout=COMMAND_TIMEOUT):
    result = systemctl(*args, timeout=timeout)
    if result.returncode != 0:
        message = m.clean_text(result.stderr or result.stdout or f"systemctl {args[0]} failed")
        raise m.HelperError(message or "systemctl failed")
    return result


def query_units(units):
    if not units:
        return {}
    try:
        result = systemctl(
            "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", *units
        )
    except m.HelperError:
        return {}
    return m.parse_show(result.stdout)


def unit_state(tid):
    unit = m.unit_name(tid)
    result = systemctl(
        "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", unit
    )
    if result.returncode != 0:
        message = m.clean_text(result.stderr or result.stdout or "systemctl show failed")
        raise m.HelperError(message or "systemctl show failed")
    return m.parse_show(result.stdout).get(unit, {})


def read_listeners():
    try:
        result = run(["ss", "-ltnH"], timeout=3)
    except m.HelperError:
        return None
    if result.returncode != 0:
        return None
    listeners = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) < 4 or ":" not in parts[3]:
            continue
        address, _, port_text = parts[3].rpartition(":")
        if not port_text.isdigit():
            continue
        address = address.strip("[]").split("%", 1)[0]
        listeners.append((address, int(port_text)))
    return listeners


def port_listening(listeners, bind, port):
    for address, listening_port in listeners:
        if listening_port != port:
            continue
        if bind in ("", "127.0.0.1", "localhost"):
            if address in ("127.0.0.1", "::1", "0.0.0.0", "::", "*", "localhost"):
                return True
        elif bind in ("0.0.0.0", "::", "*"):
            return True
        elif address == bind.strip("[]"):
            return True
    return False


def failed_log(unit):
    try:
        result = run(
            ["journalctl", "--user", "-u", unit, "-n", "1", "--no-pager", "-o", "cat"], timeout=3
        )
    except m.HelperError:
        return ""
    if result.returncode != 0:
        return ""
    line = m.clean_text(result.stdout)
    if line.startswith("--") and line.endswith("--"):
        return ""
    return line


_resolve_cache = {}


def resolve_host(host):
    if host in _resolve_cache:
        return _resolve_cache[host]
    try:
        destination, port = m.parse_host(host)
        command = ["ssh", "-G"]
        if port:
            command += ["-p", str(port)]
        command += ["--", destination]
        result = run(command, timeout=3)
        if result.returncode != 0:
            raise m.HelperError("ssh -G failed")
        info = {"hostname": "", "user": "", "port": None}
        for line in result.stdout.splitlines():
            key, _, value = line.partition(" ")
            value = value.strip()
            if key == "hostname" and value:
                info["hostname"] = m.clean_text(value, 253)
            elif key == "user" and value:
                info["user"] = m.clean_text(value, 64)
            elif key == "port" and value.isdigit():
                info["port"] = int(value)
        resolved = info if (info["hostname"] or info["user"] or info["port"]) else None
    except m.HelperError:
        resolved = None
    _resolve_cache[host] = resolved
    return resolved


def build_status(full=False):
    _resolve_cache.clear()
    cfg = m.load_config()
    tunnels = cfg["tunnels"]
    units = [m.unit_name(t["id"]) for t in tunnels]
    blocks = query_units(units)
    listeners = None
    rows = []
    for tunnel in tunnels:
        unit = m.unit_name(tunnel["id"])
        block = blocks.get(unit)
        exists = m.unit_path(tunnel["id"]).exists()
        if block:
            state = block.get("ActiveState") or "unknown"
            sub_state = block.get("SubState") or ""
            enabled = (block.get("UnitFileState") or "") == "enabled"
            result = block.get("Result") or ""
        elif not exists:
            state, sub_state, enabled, result = "missing", "", False, ""
        else:
            state, sub_state, enabled, result = "unknown", "", False, ""
        last_error = ""
        if state == "failed":
            last_error = failed_log(unit)
            if not last_error and result and result != "success":
                last_error = m.clean_text(f"Unit failed ({result})")
        listen_ok = None
        local_forwards = [f for f in tunnel["forwards"] if f["type"] in ("L", "D")]
        if state == "active" and local_forwards:
            if listeners is None:
                listeners = read_listeners()
            if listeners is not None:
                listen_ok = all(
                    port_listening(listeners, f.get("bind", ""), f["port"]) for f in local_forwards
                )
        row = {
            "id": tunnel["id"],
            "name": tunnel["name"],
            "host": tunnel["host"],
            "autostart": tunnel["autostart"],
            "forwards": tunnel["forwards"],
            "unit": unit,
            "state": state,
            "subState": sub_state,
            "enabled": enabled,
            "listenOk": listen_ok,
            "lastError": last_error,
        }
        if full:
            row["resolved"] = resolve_host(tunnel["host"])
        rows.append(row)
    summary = {
        "total": len(rows),
        "active": sum(1 for r in rows if r["state"] == "active"),
        "failed": sum(1 for r in rows if r["state"] == "failed"),
    }
    return {"ok": True, "tunnels": rows, "summary": summary}


def find_tunnel(cfg, tid):
    if not isinstance(tid, str) or not m.ID_RE.match(tid):
        raise m.HelperError("Invalid tunnel id")
    for tunnel in cfg["tunnels"]:
        if tunnel["id"] == tid:
            return tunnel
    raise m.HelperError(f"Unknown tunnel: {tid}")


def reset_failed(units):
    try:
        systemctl("reset-failed", *units)
    except m.HelperError:
        pass


def ensure_unit_file(tunnel):
    if m.unit_path(tunnel["id"]).exists():
        return False
    m.write_unit(tunnel)
    return True


def loaded_unit_path(unit):
    result = systemctl("show", "-p", "FragmentPath", "--", unit)
    if result.returncode != 0:
        message = m.clean_text(result.stderr or result.stdout or "systemctl show failed")
        raise m.HelperError(message or "systemctl show failed")
    for line in result.stdout.splitlines():
        key, _, value = line.partition("=")
        if key == "FragmentPath":
            return value.strip()
    return ""


def verify_unit_control(tid):
    unit = m.unit_name(tid)
    path = m.unit_path(tid)
    exists = path.exists()
    if exists and not m.unit_is_owned(tid):
        raise m.HelperError(f"Unit {unit} was not generated by this plugin")
    loaded = loaded_unit_path(unit)
    if not exists and loaded:
        raise m.HelperError(f"Unit {unit} is loaded from an unexpected path")
    if loaded:
        try:
            same = Path(loaded).resolve() == path.resolve()
        except OSError:
            same = False
        if not same:
            raise m.HelperError(f"Unit {unit} is loaded from an unexpected path")


def action_result(tid, operation):
    if operation not in ("start", "stop", "restart"):
        raise m.HelperError("Action must be start, stop or restart")
    cfg = m.load_config()
    tunnel = find_tunnel(cfg, tid)
    unit = m.unit_name(tid)
    verify_unit_control(tid)
    if ensure_unit_file(tunnel):
        systemctl_ok("daemon-reload")
    if operation in ("start", "restart"):
        reset_failed([unit])
    systemctl_ok(operation, unit)
    if operation == "stop":
        reset_failed([unit])
    return {"ok": True, "status": build_status()}


def all_result(operation):
    if operation not in ("start", "stop"):
        raise m.HelperError("All action must be start or stop")
    cfg = m.load_config()
    tunnels = cfg["tunnels"]
    if not tunnels:
        return {"ok": True, "status": build_status()}
    for t in tunnels:
        verify_unit_control(t["id"])
    if any(ensure_unit_file(t) for t in tunnels):
        systemctl_ok("daemon-reload")
    units = [m.unit_name(t["id"]) for t in tunnels]
    if operation == "start":
        reset_failed(units)
    systemctl_ok(operation, *units)
    return {"ok": True, "status": build_status()}


def save_result(raw_json):
    try:
        raw = json.loads(raw_json)
    except (ValueError, TypeError):
        raise m.HelperError("save input is not valid JSON")
    if not isinstance(raw, dict):
        raise m.HelperError("save input must be a JSON object")
    cfg = m.load_config()
    norm = m.normalize_tunnel(raw)
    raw_id = raw.get("id")
    if raw_id not in (None, ""):
        if not isinstance(raw_id, str) or not m.ID_RE.match(raw_id):
            raise m.HelperError("Invalid tunnel id")
        existing = find_tunnel(cfg, raw_id)
        index = cfg["tunnels"].index(existing)
        unit = m.unit_name(raw_id)
        unit_existed = m.unit_path(raw_id).exists()
        verify_unit_control(raw_id)
        previous_state = unit_state(raw_id).get("ActiveState", "")
        was_active = previous_state in ("active", "activating", "reloading")
        tunnel = {"id": raw_id, **norm}
        cfg["tunnels"][index] = tunnel
    else:
        tid = m.unique_id(norm["name"], {t["id"] for t in cfg["tunnels"]})
        unit = m.unit_name(tid)
        verify_unit_control(tid)
        tunnel = {"id": tid, **norm}
        cfg["tunnels"].append(tunnel)
        unit_existed = False
        was_active = False
    m.save_config(cfg)
    m.write_unit(tunnel)
    systemctl_ok("daemon-reload")
    systemctl_ok("enable" if tunnel["autostart"] else "disable", unit)
    if unit_existed and was_active:
        reset_failed([unit])
        systemctl_ok("restart", unit)
    elif not unit_existed and tunnel["autostart"]:
        reset_failed([unit])
        systemctl_ok("start", unit)
    return {"ok": True, "tunnel": tunnel, "status": build_status()}


def delete_result(tid):
    cfg = m.load_config()
    tunnel = find_tunnel(cfg, tid)
    unit = m.unit_name(tid)
    existed = m.unit_path(tid).exists()
    verify_unit_control(tid)
    state = unit_state(tid).get("ActiveState", "")
    if existed and state in ("active", "activating", "reloading"):
        systemctl_ok("stop", unit)
    if existed and tunnel["autostart"]:
        systemctl_ok("disable", unit)
    if existed:
        m.remove_unit(tid)
        systemctl_ok("daemon-reload")
    cfg["tunnels"] = [t for t in cfg["tunnels"] if t["id"] != tid]
    m.save_config(cfg)
    return {"ok": True, "status": build_status()}


def hosts_result():
    config = Path.home() / ".ssh" / "config"
    aliases = []
    m.expand_ssh_config(config, aliases, {"visited": set(), "bytes": 0})
    _resolve_cache.clear()
    hosts = []
    for alias in aliases[: m.MAX_HOSTS]:
        hosts.append({"alias": alias, "resolved": resolve_host(alias)})
    return {"ok": True, "hosts": hosts}


def cleanup_result():
    errors = []
    ids = set()
    try:
        for tunnel in m.load_config().get("tunnels", []):
            ids.add(tunnel["id"])
    except m.HelperError as exc:
        errors.append(m.clean_text(f"Config: {exc}"))
    try:
        directory = m.systemd_dir()
        if directory.is_dir():
            for path in directory.iterdir():
                name = path.name
                if not (name.startswith(m.UNIT_PREFIX) and name.endswith(m.UNIT_SUFFIX)):
                    continue
                tid = name[len(m.UNIT_PREFIX) : -len(m.UNIT_SUFFIX)]
                if m.ID_RE.match(tid):
                    ids.add(tid)
    except OSError as exc:
        errors.append(m.clean_text(f"Unit dir: {exc.strerror or exc}"))
    removed = []
    changed = False
    active_states = ("active", "activating", "reloading", "deactivating")
    for tid in sorted(ids):
        unit = m.unit_name(tid)
        existed = m.unit_path(tid).exists()
        if existed:
            try:
                verify_unit_control(tid)
            except m.HelperError as exc:
                errors.append(m.clean_text(f"{tid}: {exc}; skipped"))
                continue
        try:
            state = unit_state(tid).get("ActiveState", "")
        except m.HelperError as exc:
            errors.append(m.clean_text(f"{tid}: {exc}"))
            continue
        if not existed:
            if state in active_states:
                errors.append(m.clean_text(
                    f"{tid}: unit file is missing but the unit is {state}; left untouched, config kept"
                ))
            continue
        ok = True
        if state in active_states:
            try:
                systemctl_ok("stop", unit)
            except m.HelperError as exc:
                errors.append(m.clean_text(f"{tid}: {exc}"))
                ok = False
        if ok:
            try:
                systemctl_ok("disable", unit)
            except m.HelperError as exc:
                errors.append(m.clean_text(f"{tid}: {exc}"))
                ok = False
        if ok:
            try:
                m.remove_unit(tid)
                changed = True
            except m.HelperError as exc:
                errors.append(m.clean_text(f"{tid}: {exc}"))
                ok = False
        if ok:
            removed.append(tid)
    if changed:
        try:
            systemctl_ok("daemon-reload")
        except m.HelperError as exc:
            errors.append(m.clean_text(f"daemon-reload: {exc}"))
    config_file = m.config_path()
    config_removed = False
    if not errors:
        try:
            if config_file.exists():
                config_file.unlink()
                config_removed = True
        except OSError as exc:
            errors.append(m.clean_text(f"Config: {exc.strerror or exc}"))
        try:
            config_file.parent.rmdir()
        except OSError:
            pass
    result = {"ok": not errors, "removed": removed, "configRemoved": config_removed, "errors": errors}
    if errors:
        result["error"] = m.clean_text("; ".join(errors))
    return result


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if not argv:
            raise m.HelperError("Missing command")
        command = argv[0]
        if command == "status":
            result = build_status("--full" in argv[1:])
        elif command == "hosts":
            result = hosts_result()
        elif command == "save":
            if len(argv) != 2:
                raise m.HelperError("save expects one JSON argument")
            result = save_result(argv[1])
        elif command == "delete":
            if len(argv) != 2:
                raise m.HelperError("delete expects a tunnel id")
            result = delete_result(argv[1])
        elif command == "action":
            if len(argv) != 3:
                raise m.HelperError("action expects a tunnel id and an operation")
            result = action_result(argv[1], argv[2])
        elif command == "all":
            if len(argv) != 2:
                raise m.HelperError("all expects start or stop")
            result = all_result(argv[1])
        elif command == "cleanup":
            result = cleanup_result()
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result.get("ok") else 1
        else:
            raise m.HelperError(f"Unknown command: {command}")
    except m.HelperError as exc:
        print(json.dumps({"ok": False, "error": m.clean_text(str(exc))}, ensure_ascii=False))
        return 1
    except Exception as exc:  # trust boundary: never leak a traceback into the panel
        print(json.dumps({"ok": False, "error": m.clean_text(f"Internal error: {exc}")}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
