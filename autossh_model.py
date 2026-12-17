"""Pure configuration, validation and systemd unit model for nrtzhou.autossh."""

import glob
import json
import os
import re
import shlex
import tempfile
import unicodedata
from pathlib import Path

CONFIG_VERSION = 1
UNIT_PREFIX = "omarchy-autossh-"
UNIT_SUFFIX = ".service"
AUTOSSH_BIN = "/usr/bin/autossh"
ERROR_LIMIT = 140
MAX_TUNNELS = 200
MAX_FORWARDS = 32
MAX_NAME = 64
MAX_HOST = 255
MAX_HOSTS = 50
MAX_SSH_CONFIG_BYTES = 1024 * 1024
FORWARD_TYPES = ("L", "R", "D")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
HOST_TOKEN_RE = re.compile(r"^[A-Za-z0-9._@:\[\]-]+$")
ADDR_RE = re.compile(r"^[A-Za-z0-9._:\[\]-]+$")
ALIAS_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class HelperError(Exception):
    pass


def clean_text(value, limit=ERROR_LIMIT):
    text = "".join(" " if (ord(c) < 32 or ord(c) == 127) else c for c in str(value or ""))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def config_path():
    override = os.environ.get("OMARCHY_AUTOSSH_CONFIG")
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "omarchy-autossh" / "tunnels.json"


def systemd_dir():
    override = os.environ.get("OMARCHY_AUTOSSH_SYSTEMD_DIR")
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "systemd" / "user"


def atomic_write(path, text, mode):
    path = Path(path)
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    except OSError as exc:
        raise HelperError(f"Cannot write {path.name}: {exc.strerror or exc}")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise HelperError(f"Cannot write {path.name}: {exc.strerror or exc}")


def validate_name(value):
    if not isinstance(value, str):
        raise HelperError("Tunnel name must be a string")
    name = value.strip()
    if not name:
        raise HelperError("Tunnel name is required")
    if len(name) > MAX_NAME:
        raise HelperError(f"Tunnel name is longer than {MAX_NAME} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise HelperError("Tunnel name contains control characters")
    if "\\" in name:
        raise HelperError("Tunnel name must not contain backslashes")
    return name


def slugify(name):
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:40].strip("-")
    return slug or "tunnel"


def unique_id(name, existing):
    base = slugify(name)
    candidate = base
    suffix = 2
    while candidate in existing:
        tail = f"-{suffix}"
        candidate = base[: 40 - len(tail)].rstrip("-") + tail
        suffix += 1
    return candidate


def parse_host(value):
    if not isinstance(value, str):
        raise HelperError("SSH host must be a string")
    host = value.strip()
    if not host or len(host) > MAX_HOST:
        raise HelperError("SSH host is empty or too long")
    if host.startswith("-"):
        raise HelperError("SSH host must not start with '-'")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in host):
        raise HelperError("SSH host contains whitespace or control characters")
    if not HOST_TOKEN_RE.match(host) or host.count("@") > 1:
        raise HelperError("SSH host contains unsupported characters")
    user = ""
    rest = host
    if "@" in host:
        user, rest = host.split("@", 1)
        if not user:
            raise HelperError("SSH host has an empty user")
    port = None
    destination = rest
    if rest.startswith("["):
        match = re.match(r"^\[([0-9A-Fa-f:]+)\](?::([0-9]{1,5}))?$", rest)
        if not match:
            raise HelperError("SSH host has an invalid bracketed address")
        destination = f"[{match.group(1)}]"
        if match.group(2):
            port = int(match.group(2))
    elif ":" in rest:
        if rest.count(":") != 1:
            raise HelperError("SSH host IPv6 addresses must be bracketed")
        destination, port_text = rest.split(":", 1)
        if not port_text.isdigit():
            raise HelperError("SSH host port must be a number")
        port = int(port_text)
    if not destination or destination.startswith("-"):
        raise HelperError("SSH host is invalid")
    if not re.match(r"^([A-Za-z0-9._-]+|\[[0-9A-Fa-f:]+\])$", destination):
        raise HelperError("SSH host is invalid")
    if port is not None and not (1 <= port <= 65535):
        raise HelperError("SSH host port must be between 1 and 65535")
    full = (user + "@" if user else "") + destination
    return full, port


def validate_address(value, field, allow_empty=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise HelperError(f"{field} must be a string")
    address = value.strip()
    if address == "":
        if allow_empty:
            return ""
        raise HelperError(f"{field} is required")
    if len(address) > 253:
        raise HelperError(f"{field} is too long")
    if address.startswith("-") or not ADDR_RE.match(address):
        raise HelperError(f"{field} contains unsupported characters")
    if "[" in address or "]" in address:
        if not re.match(r"^\[[0-9A-Fa-f:]+\]$", address):
            raise HelperError(f"{field} has an invalid bracketed address")
    elif ":" in address:
        if not re.match(r"^[0-9A-Fa-f:.]+$", address):
            raise HelperError(f"{field} is not a valid address")
    return address


def validate_port(value, field):
    if isinstance(value, bool):
        raise HelperError(f"{field} must be a port number")
    if isinstance(value, int):
        port = value
    elif isinstance(value, str) and value.strip().isdigit():
        port = int(value.strip())
    else:
        raise HelperError(f"{field} must be a port number")
    if not (1 <= port <= 65535):
        raise HelperError(f"{field} must be between 1 and 65535")
    return port


def normalize_forwards(raw):
    if not isinstance(raw, list) or not (1 <= len(raw) <= MAX_FORWARDS):
        raise HelperError(f"Tunnel needs between 1 and {MAX_FORWARDS} forwards")
    forwards = []
    for index, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise HelperError(f"Forward {index} must be an object")
        kind = str(item.get("type", "")).upper()
        if kind not in FORWARD_TYPES:
            raise HelperError(f"Forward {index} type must be L, R or D")
        bind = validate_address(item.get("bind", ""), f"Forward {index} bind", allow_empty=True)
        port = validate_port(item.get("port"), f"Forward {index} port")
        if kind in ("L", "R"):
            target_host = validate_address(item.get("targetHost", ""), f"Forward {index} target host")
            target_port = validate_port(item.get("targetPort"), f"Forward {index} target port")
            forwards.append({
                "type": kind, "bind": bind, "port": port,
                "targetHost": target_host, "targetPort": target_port,
            })
        else:
            forwards.append({"type": "D", "bind": bind, "port": port})
    return forwards


def normalize_tunnel(raw):
    if not isinstance(raw, dict):
        raise HelperError("Tunnel must be an object")
    name = validate_name(raw.get("name", ""))
    host = raw.get("host", "")
    parse_host(host)
    host = host.strip()
    autostart = raw.get("autostart", True)
    if not isinstance(autostart, bool):
        raise HelperError("autostart must be true or false")
    return {
        "name": name,
        "host": host,
        "autostart": autostart,
        "forwards": normalize_forwards(raw.get("forwards")),
    }


def load_config():
    path = config_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"version": CONFIG_VERSION, "tunnels": []}
    except OSError as exc:
        raise HelperError(f"Cannot read config: {exc.strerror or exc}")
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise HelperError("Config file is not valid JSON")
    if not isinstance(data, dict) or data.get("version") != CONFIG_VERSION:
        raise HelperError("Unsupported config version")
    entries = data.get("tunnels", [])
    if not isinstance(entries, list) or len(entries) > MAX_TUNNELS:
        raise HelperError("Config tunnels list is invalid or too large")
    tunnels = []
    seen = set()
    for index, item in enumerate(entries, 1):
        if not isinstance(item, dict):
            raise HelperError(f"Tunnel {index} must be an object")
        tid = item.get("id")
        if not isinstance(tid, str) or not ID_RE.match(tid):
            raise HelperError(f"Tunnel {index} has an invalid id")
        if tid in seen:
            raise HelperError(f"Duplicate tunnel id: {tid}")
        seen.add(tid)
        norm = normalize_tunnel(item)
        norm["id"] = tid
        tunnels.append(norm)
    return {"version": CONFIG_VERSION, "tunnels": tunnels}


def save_config(cfg):
    text = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
    atomic_write(config_path(), text, 0o600)


def unit_name(tid):
    return f"{UNIT_PREFIX}{tid}{UNIT_SUFFIX}"


def unit_path(tid):
    return systemd_dir() / unit_name(tid)


def systemd_escape_arg(value):
    text = str(value).replace("%", "%%").replace("$", "$$")
    if re.search(r"[\s\"'\\;]", text):
        text = '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def format_address(address):
    if ":" in address and not (address.startswith("[") and address.endswith("]")):
        return f"[{address}]"
    return address


def forward_args(forwards):
    args = []
    for item in forwards:
        kind = item["type"]
        bind = item.get("bind", "")
        if kind in ("L", "R"):
            prefix = format_address(bind) + ":" if bind else ""
            target = format_address(item["targetHost"])
            spec = f"{prefix}{item['port']}:{target}:{item['targetPort']}"
        else:
            spec = f"{format_address(bind)}:{item['port']}" if bind else str(item["port"])
        args.extend([f"-{kind}", spec])
    return args


def render_unit(tunnel):
    destination, port = parse_host(tunnel["host"])
    args = [
        "-M", "0", "-N",
        "-o", "ExitOnForwardFailure=yes",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=3",
    ]
    args.extend(forward_args(tunnel["forwards"]))
    if port:
        args.extend(["-p", str(port)])
    args.extend(["--", destination])
    exec_start = " ".join(systemd_escape_arg(arg) for arg in [AUTOSSH_BIN] + args)
    description = tunnel["name"].replace("%", "%%")
    return (
        "# Generated by nrtzhou.autossh; edits are overwritten on save.\n"
        "[Unit]\n"
        f"Description=Omarchy Autossh Tunnel {description}\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        "Environment=AUTOSSH_GATETIME=0\n"
        f"ExecStart={exec_start}\n"
        # autossh exits 1 on SIGTERM; without this a manual stop reads as failed.
        "SuccessExitStatus=1\n"
        "Restart=always\n"
        "RestartSec=10\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def write_unit(tunnel):
    path = unit_path(tunnel["id"])
    atomic_write(path, render_unit(tunnel), 0o644)
    return path


def remove_unit(tid):
    try:
        unit_path(tid).unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise HelperError(f"Cannot remove unit: {exc.strerror or exc}")
    return True


def parse_show(output):
    blocks = {}
    current = None
    for line in str(output or "").splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key == "Id":
            current = value.strip()
            blocks[current] = {}
        if current is not None:
            blocks[current][key] = value.strip()
    return blocks


def expand_ssh_config(path, aliases, state, depth=0):
    if depth > 8:
        return
    try:
        real = path.resolve()
    except OSError:
        return
    if real in state["visited"]:
        return
    state["visited"].add(real)
    try:
        size = path.stat().st_size
        if size > MAX_SSH_CONFIG_BYTES or state["bytes"] + size > 2 * MAX_SSH_CONFIG_BYTES:
            return
        state["bytes"] += size
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return
    base = path.parent
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        try:
            tokens = shlex.split(stripped, comments=True)
        except ValueError:
            continue
        if not tokens:
            continue
        keyword = tokens[0].lower()
        if keyword == "host":
            for pattern in tokens[1:]:
                if not ALIAS_RE.match(pattern) or pattern.startswith("-"):
                    continue
                if pattern not in aliases and len(aliases) < MAX_HOSTS:
                    aliases.append(pattern)
        elif keyword == "include":
            for pattern in tokens[1:]:
                paths = pattern if os.path.isabs(pattern) else str(base / pattern)
                for match in sorted(glob.glob(os.path.expanduser(paths))):
                    expand_ssh_config(Path(match), aliases, state, depth + 1)
