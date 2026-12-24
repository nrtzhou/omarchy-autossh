import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELPER_PATH = ROOT / "autossh_helper.py"

spec = importlib.util.spec_from_file_location("autossh_helper", HELPER_PATH)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

model_spec = importlib.util.spec_from_file_location("autossh_model", ROOT / "autossh_model.py")
model = importlib.util.module_from_spec(model_spec)
model_spec.loader.exec_module(model)

FAKE_SCRIPT = """#!{python}
import json, os, sys
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
log = os.environ.get("FAKE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps([name] + args) + "\\n")
state = {{}}
path = os.environ.get("FAKE_STATE")
if path and os.path.exists(path):
    with open(path, encoding="utf-8") as handle:
        state = json.load(handle)
entry = state.get(name, {{}}).get(" ".join(args))
if entry is None:
    entry = {{"code": 0, "stdout": "", "stderr": ""}}
sys.stdout.write(entry.get("stdout", ""))
sys.stderr.write(entry.get("stderr", ""))
sys.exit(entry.get("code", 0))
"""


def show_block(unit, active="active", substate="running", result="success", unit_file="enabled"):
    return "\n".join([
        f"Id={unit}",
        f"ActiveState={active}",
        f"SubState={substate}",
        f"Result={result}",
        f"UnitFileState={unit_file}",
    ]) + "\n"


class HelperTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("systemctl", "journalctl", "ss", "ssh"):
            path = self.bin / name
            path.write_text(FAKE_SCRIPT.format(python=sys.executable), encoding="utf-8")
            path.chmod(0o755)
        self.home = self.root / "home"
        self.home.mkdir()
        self.config = self.root / "config" / "tunnels.json"
        self.units = self.root / "systemd" / "user"
        self.calls_log = self.root / "calls.log"
        self.state_path = self.root / "state.json"
        self.state = {}
        self.write_state()
        self.env = os.environ.copy()
        self.env.update({
            "HOME": str(self.home),
            "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", ""),
            "OMARCHY_AUTOSSH_CONFIG": str(self.config),
            "OMARCHY_AUTOSSH_SYSTEMD_DIR": str(self.units),
            "FAKE_STATE": str(self.state_path),
            "FAKE_LOG": str(self.calls_log),
        })

    def write_state(self):
        self.state_path.write_text(json.dumps(self.state), encoding="utf-8")

    def set_fake(self, name, args, code=0, stdout="", stderr=""):
        self.state.setdefault(name, {})[" ".join(args)] = {
            "code": code, "stdout": stdout, "stderr": stderr,
        }
        self.write_state()

    def calls(self):
        if not self.calls_log.exists():
            return []
        return [json.loads(line) for line in self.calls_log.read_text(encoding="utf-8").splitlines()]

    def call_names(self):
        return [(c[0], " ".join(c[1:])) for c in self.calls()]

    def run_helper(self, *args):
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(HELPER_PATH), *args],
            env=self.env, capture_output=True, text=True, timeout=15,
        )
        try:
            payload = json.loads(proc.stdout)
        except ValueError:
            self.fail(f"helper did not print JSON: stdout={proc.stdout!r} stderr={proc.stderr!r}")
        return proc.returncode, payload

    def write_config_tunnel(self, tunnel):
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(json.dumps({"version": 1, "tunnels": [tunnel]}), encoding="utf-8")

    def write_unit_for(self, tunnel):
        helper_path = self.units / model.unit_name(tunnel["id"])
        helper_path.parent.mkdir(parents=True, exist_ok=True)
        helper_path.write_text(model.render_unit(tunnel), encoding="utf-8")
        return helper_path

    def tunnel(self, **overrides):
        base = {
            "id": "relay-redis",
            "name": "Relay Redis",
            "host": "relay",
            "autostart": True,
            "forwards": [{"type": "L", "bind": "127.0.0.1", "port": 6379, "targetHost": "127.0.0.1", "targetPort": 6379}],
        }
        base.update(overrides)
        return base


class PureLogicTests(unittest.TestCase):
    def test_parse_host_forms(self):
        self.assertEqual(model.parse_host("relay"), ("relay", None))
        self.assertEqual(model.parse_host("root@example.com:2222"), ("root@example.com", 2222))
        self.assertEqual(model.parse_host("root@[2001:db8::1]:2200"), ("root@[2001:db8::1]", 2200))
        self.assertEqual(model.parse_host("[2001:db8::1]"), ("[2001:db8::1]", None))
        for bad in ("", "-oProxyCommand=id", "host name", "host\nname", "a:b:c", "a@", "@host",
                    "host:notaport", "host:70000", "foo[bar]"):
            with self.subTest(bad=bad):
                with self.assertRaises(model.HelperError):
                    model.parse_host(bad)

    def test_forward_validation_and_args(self):
        forwards = model.normalize_forwards([
            {"type": "l", "bind": "127.0.0.1", "port": "6379", "targetHost": "localhost", "targetPort": 6379},
            {"type": "R", "bind": "", "port": 8080, "targetHost": "2001:db8::1", "targetPort": 80},
            {"type": "D", "bind": "", "port": 1080},
        ])
        self.assertEqual(model.forward_args(forwards), [
            "-L", "127.0.0.1:6379:localhost:6379",
            "-R", "8080:[2001:db8::1]:80",
            "-D", "1080",
        ])
        bad_cases = [
            [],
            [{"type": "X", "port": 1}],
            [{"type": "L", "port": 0, "targetHost": "a", "targetPort": 1}],
            [{"type": "L", "port": 70000, "targetHost": "a", "targetPort": 1}],
            [{"type": "L", "port": True, "targetHost": "a", "targetPort": 1}],
            [{"type": "L", "bind": "-oProxyCommand=id", "port": 1, "targetHost": "a", "targetPort": 1}],
            [{"type": "L", "bind": "127.0.0.1;id", "port": 1, "targetHost": "a", "targetPort": 1}],
            [{"type": "L", "bind": "127.0.0.1", "port": 1, "targetHost": "a b", "targetPort": 1}],
            [{"type": "R", "port": 1, "targetHost": "a%h", "targetPort": 1}],
            [{"type": "L", "port": 1, "targetHost": "a[", "targetPort": 1}],
            [{"type": "D", "bind": "foo]bar[", "port": 1}],
        ]
        for case in bad_cases:
            with self.subTest(case=case):
                with self.assertRaises(model.HelperError):
                    model.normalize_forwards(case)

    def test_name_and_id_generation(self):
        self.assertEqual(model.slugify("Relay Redis"), "relay-redis")
        self.assertEqual(model.slugify("中文名称"), "tunnel")
        self.assertEqual(model.unique_id("Relay Redis", {"relay-redis", "relay-redis-2"}), "relay-redis-3")
        self.assertEqual(model.unique_id("x" * 60, {"x" * 40}), "x" * 38 + "-2")
        with self.assertRaises(model.HelperError):
            model.validate_name("bad\nname")
        with self.assertRaises(model.HelperError):
            model.validate_name("trailing\\")
        with self.assertRaises(model.HelperError):
            model.validate_name("")
        with self.assertRaises(model.HelperError):
            model.validate_name("x" * 65)

    def test_unit_rendering(self):
        tunnel = {
            "id": "mixed",
            "name": "100% tunnel",
            "host": "root@example.com:2222",
            "autostart": True,
            "forwards": [
                {"type": "L", "bind": "127.0.0.1", "port": 6379, "targetHost": "127.0.0.1", "targetPort": 6379},
                {"type": "R", "bind": "", "port": 8080, "targetHost": "localhost", "targetPort": 80},
                {"type": "D", "bind": "", "port": 1080},
            ],
        }
        unit = model.render_unit(tunnel)
        self.assertIn("Description=Omarchy Autossh Tunnel 100%% tunnel", unit)
        self.assertIn("Environment=AUTOSSH_GATETIME=0", unit)
        self.assertIn("SuccessExitStatus=1", unit)
        self.assertIn("Restart=always", unit)
        self.assertIn("RestartSec=10", unit)
        self.assertIn("WantedBy=default.target", unit)
        self.assertIn(
            "ExecStart=/usr/bin/autossh -M 0 -N -o ExitOnForwardFailure=yes "
            "-o ServerAliveInterval=30 -o ServerAliveCountMax=3 "
            "-L 127.0.0.1:6379:127.0.0.1:6379 -R 8080:localhost:80 -D 1080 "
            "-p 2222 -- root@example.com",
            unit,
        )
        self.assertEqual(model.systemd_escape_arg("a b"), '"a b"')
        self.assertEqual(model.systemd_escape_arg("100%$x"), "100%%$$x")
        self.assertEqual(model.systemd_escape_arg('a"b\\c'), '"a\\"b\\\\c"')


class ConfigTests(HelperTestCase):
    def test_config_roundtrip_and_corruption(self):
        _, status = self.run_helper("status")
        self.assertTrue(status["ok"])
        self.assertEqual(status["tunnels"], [])

        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--",
                                    "omarchy-autossh-relay-redis.service"],
                      stdout=show_block("omarchy-autossh-relay-redis.service"))
        self.set_fake("ss", ["-ltnH"], stdout="LISTEN 0 4096 127.0.0.1:6379 0.0.0.0:*\n")
        code, saved = self.run_helper("save", json.dumps({
            "name": "Relay Redis", "host": "relay", "autostart": True,
            "forwards": [{"type": "L", "bind": "127.0.0.1", "port": 6379, "targetHost": "127.0.0.1", "targetPort": 6379}],
        }))
        self.assertEqual(code, 0)
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["tunnel"]["id"], "relay-redis")
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o600)
        self.assertTrue((self.units / "omarchy-autossh-relay-redis.service").exists())
        self.assertEqual(saved["status"]["summary"], {"total": 1, "active": 1, "failed": 0})
        self.assertTrue(saved["status"]["tunnels"][0]["listenOk"])

        original = self.config.read_text(encoding="utf-8")
        self.config.write_text("{not json", encoding="utf-8")
        code, failed = self.run_helper("status")
        self.assertEqual(code, 1)
        self.assertFalse(failed["ok"])
        code, failed = self.run_helper("save", json.dumps({"name": "Another", "host": "relay",
                                                           "forwards": [{"type": "D", "port": 1080}]}))
        self.assertEqual(code, 1)
        self.assertEqual(self.config.read_text(encoding="utf-8"), "{not json")
        self.assertNotEqual(original, "{not json")

        self.config.write_text(json.dumps({"version": 99, "tunnels": []}), encoding="utf-8")
        _, failed = self.run_helper("status")
        self.assertFalse(failed["ok"])

    def test_load_rejects_duplicate_and_invalid_config(self):
        self.write_config_tunnel(tunnel := self.tunnel())
        self.config.write_text(json.dumps({"version": 1, "tunnels": [tunnel, dict(tunnel)]}), encoding="utf-8")
        _, result = self.run_helper("status")
        self.assertFalse(result["ok"])
        self.assertIn("Duplicate", result["error"])
        self.config.write_text(json.dumps({"version": 1, "tunnels": [self.tunnel(host="-oProxyCommand=id")]}), encoding="utf-8")
        _, result = self.run_helper("status")
        self.assertFalse(result["ok"])


class LifecycleTests(HelperTestCase):
    def test_create_autostart_true_enables_and_starts(self):
        unit = "omarchy-autossh-relay-redis.service"
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", unit],
                      stdout=show_block(unit))
        self.set_fake("ss", ["-ltnH"], stdout="LISTEN 0 4096 127.0.0.1:6379 0.0.0.0:*\n")
        code, result = self.run_helper("save", json.dumps({
            "name": "Relay Redis", "host": "relay", "autostart": True,
            "forwards": [{"type": "L", "bind": "127.0.0.1", "port": 6379, "targetHost": "127.0.0.1", "targetPort": 6379}],
        }))
        self.assertEqual(code, 0, result)
        names = self.call_names()
        self.assertIn(("systemctl", "--user daemon-reload"), names)
        self.assertIn(("systemctl", f"--user enable {unit}"), names)
        self.assertIn(("systemctl", f"--user reset-failed {unit}"), names)
        self.assertIn(("systemctl", f"--user start {unit}"), names)
        self.assertLess(names.index(("systemctl", "--user daemon-reload")), names.index(("systemctl", f"--user enable {unit}")))
        self.assertLess(names.index(("systemctl", f"--user reset-failed {unit}")), names.index(("systemctl", f"--user start {unit}")))
        unit_text = (self.units / unit).read_text(encoding="utf-8")
        self.assertIn("ExecStart=/usr/bin/autossh -M 0 -N", unit_text)

    def test_create_autostart_false_does_not_start(self):
        unit = "omarchy-autossh-idle-tunnel.service"
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", unit],
                      stdout=show_block(unit, active="inactive", substate="dead", unit_file="disabled"))
        code, result = self.run_helper("save", json.dumps({
            "name": "Idle Tunnel", "host": "relay", "autostart": False,
            "forwards": [{"type": "D", "port": 1080}],
        }))
        self.assertEqual(code, 0, result)
        names = self.call_names()
        self.assertIn(("systemctl", f"--user disable {unit}"), names)
        self.assertFalse(any("start" in args or "restart" in args for _, args in names))
        self.assertEqual(result["status"]["tunnels"][0]["state"], "inactive")

    def test_update_active_restarts_and_inactive_does_not_start(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        self.write_unit_for(tunnel)
        unit = "omarchy-autossh-relay-redis.service"
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", unit],
                      stdout=show_block(unit, active="active", substate="running"))
        updated = dict(tunnel, forwards=[{"type": "D", "bind": "", "port": 1080}], autostart=False)
        code, result = self.run_helper("save", json.dumps(updated))
        self.assertEqual(code, 0, result)
        names = self.call_names()
        self.assertIn(("systemctl", f"--user restart {unit}"), names)
        self.assertIn(("systemctl", f"--user disable {unit}"), names)
        self.assertFalse(any(args.split()[-2:] == ["start", unit] for _, args in names))
        self.assertIn("-D 1080", (self.units / unit).read_text(encoding="utf-8"))

        self.calls_log.unlink()
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", unit],
                      stdout=show_block(unit, active="inactive", substate="dead", unit_file="disabled"))
        code, result = self.run_helper("save", json.dumps(dict(updated, name="Renamed", autostart=True)))
        self.assertEqual(code, 0, result)
        names = self.call_names()
        self.assertIn(("systemctl", f"--user enable {unit}"), names)
        self.assertFalse(any("restart" in args or args.split()[-2:] == ["start", unit] for _, args in names))

    def test_delete_active_and_inactive(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        self.write_unit_for(tunnel)
        unit = "omarchy-autossh-relay-redis.service"
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", unit],
                      stdout=show_block(unit, active="active", substate="running"))
        code, result = self.run_helper("delete", "relay-redis")
        self.assertEqual(code, 0, result)
        names = self.call_names()
        self.assertIn(("systemctl", f"--user stop {unit}"), names)
        self.assertIn(("systemctl", f"--user disable {unit}"), names)
        self.assertIn(("systemctl", "--user daemon-reload"), names)
        self.assertFalse((self.units / unit).exists())
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8"))["tunnels"], [])

        idle = self.tunnel(id="idle", name="Idle", autostart=False)
        self.write_config_tunnel(idle)
        self.write_unit_for(idle)
        self.calls_log.unlink()
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--",
                                    "omarchy-autossh-idle.service"],
                      stdout=show_block("omarchy-autossh-idle.service", active="inactive", substate="dead", unit_file="disabled"))
        code, result = self.run_helper("delete", "idle")
        self.assertEqual(code, 0, result)
        names = self.call_names()
        self.assertFalse(any("stop" in args or "disable" in args for _, args in names))

    def test_save_refuses_to_overwrite_foreign_unit(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        unit = "omarchy-autossh-relay-redis.service"
        foreign = self.units / unit
        foreign.parent.mkdir(parents=True, exist_ok=True)
        original = "[Unit]\nDescription=Some other service\n"
        foreign.write_text(original, encoding="utf-8")
        before = self.config.read_text(encoding="utf-8")
        code, result = self.run_helper("save", json.dumps(dict(tunnel, name="Renamed")))
        self.assertEqual(code, 1, result)
        self.assertIn("not generated by this plugin", result["error"])
        self.assertEqual(foreign.read_text(encoding="utf-8"), original)
        self.assertEqual(self.config.read_text(encoding="utf-8"), before)
        self.assertEqual(self.call_names(), [])

    def test_create_refuses_foreign_unit(self):
        foreign = self.units / "omarchy-autossh-relay-redis.service"
        foreign.parent.mkdir(parents=True, exist_ok=True)
        foreign.write_text("[Unit]\nDescription=Some other service\n", encoding="utf-8")
        code, result = self.run_helper("save", json.dumps({
            "name": "Relay Redis", "host": "relay", "autostart": True,
            "forwards": [{"type": "D", "port": 1080}],
        }))
        self.assertEqual(code, 1, result)
        self.assertIn("not generated by this plugin", result["error"])
        self.assertTrue(foreign.exists())
        self.assertFalse(self.config.exists())
        self.assertEqual(self.call_names(), [])

    def test_delete_refuses_foreign_unit(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        foreign = self.units / "omarchy-autossh-relay-redis.service"
        foreign.parent.mkdir(parents=True, exist_ok=True)
        foreign.write_text("[Unit]\nDescription=Some other service\n", encoding="utf-8")
        code, result = self.run_helper("delete", "relay-redis")
        self.assertEqual(code, 1, result)
        self.assertIn("not generated by this plugin", result["error"])
        self.assertTrue(foreign.exists())
        self.assertEqual(len(json.loads(self.config.read_text(encoding="utf-8"))["tunnels"]), 1)
        self.assertEqual(self.call_names(), [])

    def test_actions_refuse_foreign_unit(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        foreign = self.units / "omarchy-autossh-relay-redis.service"
        foreign.parent.mkdir(parents=True, exist_ok=True)
        foreign.write_text("[Unit]\nDescription=Some other service\n", encoding="utf-8")
        for operation in ("start", "stop", "restart"):
            code, result = self.run_helper("action", "relay-redis", operation)
            self.assertEqual(code, 1, result)
            self.assertIn("not generated by this plugin", result["error"])
        code, result = self.run_helper("all", "start")
        self.assertEqual(code, 1, result)
        self.assertIn("not generated by this plugin", result["error"])
        self.assertEqual(self.call_names(), [])

    def test_action_refuses_unit_loaded_from_unexpected_path(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        self.write_unit_for(tunnel)
        unit = "omarchy-autossh-relay-redis.service"
        other = self.root / "elsewhere" / unit
        self.set_fake("systemctl", ["--user", "show", "-p", "FragmentPath", "--", unit],
                      stdout=f"FragmentPath={other}\n")
        code, result = self.run_helper("action", "relay-redis", "start")
        self.assertEqual(code, 1, result)
        self.assertIn("unexpected path", result["error"])
        names = self.call_names()
        self.assertFalse(any("start" in args or "reset-failed" in args for _, args in names))

    def test_all_refuses_foreign_unit_before_acting(self):
        t1 = self.tunnel()
        t2 = self.tunnel(id="server-db", name="Server DB", host="server")
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(json.dumps({"version": 1, "tunnels": [t1, t2]}), encoding="utf-8")
        self.write_unit_for(t1)
        foreign = self.units / model.unit_name("server-db")
        foreign.write_text("[Unit]\nDescription=Some other service\n", encoding="utf-8")
        code, result = self.run_helper("all", "start")
        self.assertEqual(code, 1, result)
        self.assertIn("not generated by this plugin", result["error"])
        names = self.call_names()
        self.assertFalse(any("start" in args or "reset-failed" in args or "daemon-reload" in args for _, args in names))

    def test_action_refuses_when_loaded_path_query_fails(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        self.write_unit_for(tunnel)
        unit = "omarchy-autossh-relay-redis.service"
        self.set_fake("systemctl", ["--user", "show", "-p", "FragmentPath", "--", unit],
                      code=1, stderr="systemd unavailable")
        code, result = self.run_helper("action", "relay-redis", "start")
        self.assertEqual(code, 1, result)
        self.assertIn("systemd unavailable", result["error"])
        names = self.call_names()
        self.assertFalse(any("start" in args or "reset-failed" in args for _, args in names))

    def test_save_refuses_unit_loaded_from_unexpected_path(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        self.write_unit_for(tunnel)
        unit = "omarchy-autossh-relay-redis.service"
        before = self.config.read_text(encoding="utf-8")
        self.set_fake("systemctl", ["--user", "show", "-p", "FragmentPath", "--", unit],
                      stdout=f"FragmentPath={self.root / 'elsewhere' / unit}\n")
        code, result = self.run_helper("save", json.dumps(dict(tunnel, name="Renamed")))
        self.assertEqual(code, 1, result)
        self.assertIn("unexpected path", result["error"])
        self.assertEqual(self.config.read_text(encoding="utf-8"), before)
        names = self.call_names()
        self.assertFalse(any("restart" in args or "daemon-reload" in args for _, args in names))

    def test_delete_refuses_unit_loaded_from_unexpected_path(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        self.write_unit_for(tunnel)
        unit = "omarchy-autossh-relay-redis.service"
        self.set_fake("systemctl", ["--user", "show", "-p", "FragmentPath", "--", unit],
                      stdout=f"FragmentPath={self.root / 'elsewhere' / unit}\n")
        code, result = self.run_helper("delete", "relay-redis")
        self.assertEqual(code, 1, result)
        self.assertIn("unexpected path", result["error"])
        self.assertTrue((self.units / unit).exists())
        self.assertEqual(len(json.loads(self.config.read_text(encoding="utf-8"))["tunnels"]), 1)
        names = self.call_names()
        self.assertFalse(any("stop" in args or "disable" in args for _, args in names))

    def test_actions_and_all(self):
        t1 = self.tunnel()
        t2 = self.tunnel(id="server-db", name="Server DB", host="server")
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(json.dumps({"version": 1, "tunnels": [t1, t2]}), encoding="utf-8")
        self.write_unit_for(t1)
        self.write_unit_for(t2)
        unit1, unit2 = "omarchy-autossh-relay-redis.service", "omarchy-autossh-server-db.service"
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", unit1, unit2],
                      stdout=show_block(unit1) + "\n" + show_block(unit2))

        code, result = self.run_helper("action", "relay-redis", "start")
        self.assertEqual(code, 0, result)
        names = self.call_names()
        self.assertIn(("systemctl", f"--user reset-failed {unit1}"), names)
        self.assertIn(("systemctl", f"--user start {unit1}"), names)

        self.calls_log.unlink()
        code, _ = self.run_helper("action", "relay-redis", "restart")
        self.assertEqual(code, 0)
        names = self.call_names()
        self.assertIn(("systemctl", f"--user reset-failed {unit1}"), names)
        self.assertIn(("systemctl", f"--user restart {unit1}"), names)

        self.calls_log.unlink()
        code, _ = self.run_helper("action", "relay-redis", "stop")
        self.assertEqual(code, 0)
        names = self.call_names()
        self.assertIn(("systemctl", f"--user stop {unit1}"), names)
        self.assertIn(("systemctl", f"--user reset-failed {unit1}"), names)

        self.calls_log.unlink()
        code, _ = self.run_helper("all", "start")
        self.assertEqual(code, 0)
        names = self.call_names()
        self.assertIn(("systemctl", f"--user reset-failed {unit1} {unit2}"), names)
        self.assertIn(("systemctl", f"--user start {unit1} {unit2}"), names)

        self.calls_log.unlink()
        code, _ = self.run_helper("all", "stop")
        self.assertEqual(code, 0)
        self.assertIn(("systemctl", f"--user stop {unit1} {unit2}"), self.call_names())

        code, failed = self.run_helper("action", "missing", "start")
        self.assertEqual(code, 1)
        self.assertFalse(failed["ok"])
        code, failed = self.run_helper("action", "relay-redis", "bounce")
        self.assertEqual(code, 1)
        self.assertFalse(failed["ok"])

    def test_system_command_failure_is_reported(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        self.write_unit_for(tunnel)
        unit = "omarchy-autossh-relay-redis.service"
        self.set_fake("systemctl", ["--user", "start", unit], code=1, stderr="Failed to start: boom\nsecond line")
        code, result = self.run_helper("action", "relay-redis", "start")
        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "Failed to start: boom second line")


class StatusTests(HelperTestCase):
    def test_status_merges_systemd_listeners_logs_and_host(self):
        active = self.tunnel()
        failed = {
            "id": "office-db", "name": "Office DB", "host": "office", "autostart": False,
            "forwards": [{"type": "R", "bind": "", "port": 5432, "targetHost": "localhost", "targetPort": 5432},
                         {"type": "D", "bind": "0.0.0.0", "port": 1080}],
        }
        stopped = {
            "id": "server-web", "name": "Server Web", "host": "server", "autostart": True,
            "forwards": [{"type": "L", "bind": "", "port": 8080, "targetHost": "localhost", "targetPort": 80}],
        }
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(json.dumps({"version": 1, "tunnels": [active, failed, stopped]}), encoding="utf-8")
        for tunnel in (active, failed, stopped):
            self.write_unit_for(tunnel)
        unit_a = "omarchy-autossh-relay-redis.service"
        unit_f = "omarchy-autossh-office-db.service"
        unit_s = "omarchy-autossh-server-web.service"
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--",
                                    unit_a, unit_f, unit_s],
                      stdout="\n".join([
                          show_block(unit_a, active="active", substate="running", unit_file="enabled"),
                          show_block(unit_f, active="failed", substate="failed", result="exit-code", unit_file="disabled"),
                          show_block(unit_s, active="inactive", substate="dead", unit_file="enabled"),
                      ]))
        self.set_fake("ss", ["-ltnH"], stdout=(
            "LISTEN 0 4096 127.0.0.1:6379 0.0.0.0:*\n"
            "LISTEN 0 4096 [::]:1080 [::]:*\n"
            "LISTEN 0 4096 0.0.0.0:9999 0.0.0.0:*\n"
        ))
        self.set_fake("journalctl", ["--user", "-u", unit_f, "-n", "1", "--no-pager", "-o", "cat"],
                      stdout="bind [127.0.0.1]:5432: Address already in use\n")
        self.set_fake("ssh", ["-G", "--", "relay"],
                      stdout="user root\nhostname 150.138.83.197\nport 18215\n")

        code, status = self.run_helper("status", "--full")
        self.assertEqual(code, 0, status)
        self.assertEqual(status["summary"], {"total": 3, "active": 1, "failed": 1})
        by_id = {t["id"]: t for t in status["tunnels"]}
        self.assertEqual(by_id["relay-redis"]["state"], "active")
        self.assertTrue(by_id["relay-redis"]["listenOk"])
        self.assertEqual(by_id["relay-redis"]["resolved"], {"hostname": "150.138.83.197", "user": "root", "port": 18215})
        self.assertEqual(by_id["office-db"]["state"], "failed")
        self.assertIsNone(by_id["office-db"]["listenOk"])
        self.assertIn("Address already in use", by_id["office-db"]["lastError"])
        self.assertEqual(by_id["server-web"]["state"], "inactive")
        self.assertIsNone(by_id["server-web"]["listenOk"])
        self.assertTrue(by_id["server-web"]["enabled"])
        self.assertFalse(by_id["office-db"]["enabled"])

    def test_missing_unit_and_unknown_commands(self):
        tunnel = self.tunnel()
        self.write_config_tunnel(tunnel)
        code, status = self.run_helper("status")
        self.assertEqual(code, 0, status)
        self.assertEqual(status["tunnels"][0]["state"], "missing")

        self.write_unit_for(tunnel)
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--",
                                    "omarchy-autossh-relay-redis.service"], code=1, stderr="oops")
        code, status = self.run_helper("status")
        self.assertEqual(code, 0, status)
        self.assertEqual(status["tunnels"][0]["state"], "unknown")

        env = dict(self.env)
        env["PATH"] = ""
        proc = subprocess.run([sys.executable, "-I", "-B", str(HELPER_PATH), "status"], env=env,
                              capture_output=True, text=True, timeout=15)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["ok"], True)
        self.assertEqual(payload["tunnels"][0]["state"], "unknown")
        self.assertIsNone(payload["tunnels"][0]["listenOk"])

    def test_hosts_from_ssh_config_with_include(self):
        ssh_dir = self.home / ".ssh"
        (ssh_dir / "conf.d").mkdir(parents=True)
        (ssh_dir / "config").write_text(
            "# comment\n"
            "Host relay server office\n"
            "  HostName example.com\n"
            "Host *.wild\n"
            "  HostName wild\n"
            "Include conf.d/*.conf\n"
            "Host relay\n",
            encoding="utf-8",
        )
        (ssh_dir / "conf.d" / "extra.conf").write_text("Host included\n  HostName 10.0.0.1\n", encoding="utf-8")
        self.set_fake("ssh", ["-G", "--", "relay"],
                      stdout="user root\nhostname 1.2.3.4\nport 22\n")
        code, result = self.run_helper("hosts")
        self.assertEqual(code, 0, result)
        aliases = [h["alias"] for h in result["hosts"]]
        self.assertEqual(aliases, ["relay", "server", "office", "included"])
        self.assertEqual(result["hosts"][0]["resolved"]["hostname"], "1.2.3.4")
        self.assertIsNone(result["hosts"][1]["resolved"])


class CleanupTests(HelperTestCase):
    def write_config(self, tunnels):
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(json.dumps({"version": 1, "tunnels": tunnels}), encoding="utf-8")

    def test_cleanup_removes_units_config_and_orphans(self):
        relay = self.tunnel()
        office = self.tunnel(
            id="office-db", name="Office DB", host="office", autostart=False,
            forwards=[{"type": "D", "bind": "", "port": 1080}],
        )
        self.write_config([relay, office])
        self.write_unit_for(relay)
        self.write_unit_for(office)
        orphan = self.units / "omarchy-autossh-orphan.service"
        orphan.write_text(model.UNIT_MARKER, encoding="utf-8")
        relay_unit = model.unit_name("relay-redis")
        office_unit = model.unit_name("office-db")
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", relay_unit],
                      stdout=show_block(relay_unit, "active"))
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", office_unit],
                      stdout=show_block(office_unit, "inactive", "dead", "success", "disabled"))
        code, result = self.run_helper("cleanup")
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["removed"], ["office-db", "orphan", "relay-redis"])
        self.assertTrue(result["configRemoved"])
        self.assertEqual(result["errors"], [])
        self.assertFalse(self.config.exists())
        self.assertFalse(self.config.parent.exists())
        self.assertFalse(self.units.joinpath(relay_unit).exists())
        self.assertFalse(self.units.joinpath(office_unit).exists())
        self.assertFalse(orphan.exists())
        names = self.call_names()
        self.assertIn(("systemctl", f"--user stop {relay_unit}"), names)
        self.assertIn(("systemctl", f"--user disable {relay_unit}"), names)
        self.assertIn(("systemctl", f"--user disable {office_unit}"), names)
        self.assertIn(("systemctl", "--user disable omarchy-autossh-orphan.service"), names)
        self.assertIn(("systemctl", "--user daemon-reload"), names)
        stop_index = names.index(("systemctl", f"--user stop {relay_unit}"))
        disable_index = names.index(("systemctl", f"--user disable {relay_unit}"))
        self.assertLess(stop_index, disable_index)

    def test_cleanup_reports_errors_but_still_removes_owned_units(self):
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text("{broken", encoding="utf-8")
        orphan = self.units / "omarchy-autossh-orphan.service"
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_text(model.UNIT_MARKER, encoding="utf-8")
        code, result = self.run_helper("cleanup")
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertFalse(result["configRemoved"])
        self.assertIn("orphan", result["removed"])
        self.assertTrue(any("Config" in error for error in result["errors"]))
        self.assertTrue(self.config.exists())
        self.assertFalse(orphan.exists())

    def test_cleanup_skips_foreign_units(self):
        tunnel = self.tunnel()
        self.write_config([tunnel])
        foreign = self.units / model.unit_name("relay-redis")
        foreign.parent.mkdir(parents=True, exist_ok=True)
        foreign.write_text("[Unit]\nDescription=Some other service\n", encoding="utf-8")
        code, result = self.run_helper("cleanup")
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertFalse(result["configRemoved"])
        self.assertNotIn("relay-redis", result["removed"])
        self.assertTrue(any("not generated by this plugin" in error for error in result["errors"]))
        self.assertTrue(foreign.exists())
        self.assertTrue(self.config.exists())
        self.assertEqual(self.call_names(), [])

    def test_cleanup_skips_unit_loaded_from_unexpected_path(self):
        tunnel = self.tunnel()
        self.write_config([tunnel])
        self.write_unit_for(tunnel)
        unit = model.unit_name("relay-redis")
        self.set_fake("systemctl", ["--user", "show", "-p", "FragmentPath", "--", unit],
                      stdout=f"FragmentPath={self.root / 'elsewhere' / unit}\n")
        code, result = self.run_helper("cleanup")
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertFalse(result["configRemoved"])
        self.assertEqual(result["removed"], [])
        self.assertTrue(any("unexpected path" in error for error in result["errors"]))
        self.assertTrue((self.units / unit).exists())
        self.assertTrue(self.config.exists())
        names = self.call_names()
        self.assertFalse(any("stop" in args or "disable" in args for _, args in names))

    def test_cleanup_keeps_unit_and_config_when_state_query_fails(self):
        tunnel = self.tunnel()
        self.write_config([tunnel])
        self.write_unit_for(tunnel)
        unit = model.unit_name("relay-redis")
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", unit],
                      code=1, stderr="systemd unavailable")
        code, result = self.run_helper("cleanup")
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertFalse(result["configRemoved"])
        self.assertEqual(result["removed"], [])
        self.assertTrue(any("systemd unavailable" in error for error in result["errors"]))
        self.assertTrue((self.units / unit).exists())
        self.assertTrue(self.config.exists())
        names = self.call_names()
        self.assertFalse(any("stop" in args or "disable" in args or "daemon-reload" in args for _, args in names))

    def test_cleanup_keeps_config_when_active_unit_file_is_missing(self):
        tunnel = self.tunnel()
        self.write_config([tunnel])
        unit = model.unit_name("relay-redis")
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", unit],
                      stdout=show_block(unit, "active"))
        code, result = self.run_helper("cleanup")
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertFalse(result["configRemoved"])
        self.assertEqual(result["removed"], [])
        self.assertTrue(any("missing" in error for error in result["errors"]))
        self.assertTrue(self.config.exists())
        names = self.call_names()
        self.assertFalse(any("stop" in args or "disable" in args or "daemon-reload" in args for _, args in names))

    def test_cleanup_keeps_unit_and_config_when_stop_fails(self):
        tunnel = self.tunnel()
        self.write_config([tunnel])
        self.write_unit_for(tunnel)
        unit = model.unit_name("relay-redis")
        self.set_fake("systemctl", ["--user", "show", "-p", "Id,ActiveState,SubState,Result,UnitFileState", "--", unit],
                      stdout=show_block(unit, "active"))
        self.set_fake("systemctl", ["--user", "stop", unit], code=1, stderr="stop failed")
        code, result = self.run_helper("cleanup")
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertFalse(result["configRemoved"])
        self.assertEqual(result["removed"], [])
        self.assertTrue(any("stop failed" in error for error in result["errors"]))
        self.assertTrue((self.units / unit).exists())
        self.assertTrue(self.config.exists())
        names = self.call_names()
        self.assertFalse(any("disable" in args for _, args in names))
        self.assertFalse(any("daemon-reload" in args for _, args in names))


if __name__ == "__main__":
    unittest.main()
