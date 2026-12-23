# Omarchy Autossh

[简体中文](README.zh-CN.md)

Omarchy bar plugin for autossh: see every tunnel's state, start/stop/restart, and create, edit, or delete tunnels from a keyboard-driven panel styled after Omarchy's Tailscale widget.

![Autossh panel](preview.png)

## Requirements

- Omarchy's Quickshell desktop (`qs.Commons` and `qs.Ui`)
- `autossh` (`/usr/bin/autossh`)
- `python3` (standard library only; the helper runs with `python3 -I -B`)
- A running `systemd --user` manager

SSH hosts are selected from the `Host` aliases in `~/.ssh/config`, so identity files, ports, and jump hosts are resolved by OpenSSH. Password-only hosts are out of scope because autossh runs under `systemd --user` without a terminal to answer prompts; keys protected by a passphrase cannot be unlocked interactively either.

## Install

```bash
omarchy plugin add https://github.com/nrtzhou/omarchy-autossh.git --enable
omarchy plugin validate ~/.config/omarchy/plugins/nrtzhou.autossh
```

`omarchy plugin add` clones the repository into `~/.config/omarchy/plugins/nrtzhou.autossh`, validates `manifest.json`, and refuses an already-used plugin id. With `--enable` it asks for a bar section interactively; non-interactive installs can pass `--yes` to use the manifest's `defaultSection` (`right`). For a development checkout, link it in place instead:

```bash
ln -sfn "$PWD" ~/.config/omarchy/plugins/nrtzhou.autossh
omarchy-shell shell rescanPlugins
omarchy plugin enable nrtzhou.autossh --section right
```

Saving a file under the plugin folder reloads it in the running shell. Run `omarchy agent look plugin .` to render the bar widget without touching the bar.

## Update and disable

```bash
omarchy plugin update nrtzhou.autossh
omarchy plugin disable nrtzhou.autossh
omarchy plugin enable nrtzhou.autossh --section right
```

- **Update** fetches `origin HEAD`, fast-forwards only (local modifications block it), re-validates the plugin and rolls back on validation failure, then reloads the shell plugin. Tunnel definitions and systemd units live outside the plugin directory and are untouched by an update. Existing units are self-contained; an updated helper will not rewrite a unit until that tunnel is saved again.
- **Disable** unloads the bar widget and stops polling; running systemd units and the config file stay in place. **Enable** brings the widget back.

## Uninstall and cleanup

Omarchy has no uninstall hook: `omarchy plugin remove nrtzhou.autossh` only disables and deletes the plugin folder (or symlink). It does **not** stop or remove the generated units in `~/.config/systemd/user/omarchy-autossh-*.service`, nor `~/.config/omarchy-autossh/tunnels.json`. Those units are intentionally self-contained so they keep running if the plugin is disabled or removed.

For a clean uninstall, remove plugin-managed units and config first, while the helper still exists:

```bash
python3 -I -B ~/.config/omarchy/plugins/nrtzhou.autossh/autossh_helper.py cleanup
omarchy plugin remove nrtzhou.autossh --yes
```

`cleanup` stops every active plugin-managed unit, disables and deletes every `omarchy-autossh-*.service` found in the config and user unit directory (including orphans not present in the config), runs `systemctl --user daemon-reload`, deletes `tunnels.json` and removes the config directory if it is empty. It prints one JSON object such as `{"ok":true,"removed":["relay-redis"],"configRemoved":true,"errors":[]}` and exits 1 if any step failed. Deleting every tunnel from the panel first is an equivalent alternative for the units; run `cleanup` afterwards to remove the config file as well.

If the plugin folder was already removed, clean up manually:

```bash
systemctl --user list-unit-files 'omarchy-autossh-*'
systemctl --user disable --now omarchy-autossh-*.service
rm -f ~/.config/systemd/user/omarchy-autossh-*.service
systemctl --user daemon-reload
rm -rf ~/.config/omarchy-autossh
```

Only run the wildcard unit commands when the list output shows matching units. If the plugin is re-enabled after a manual cleanup, the config starts empty again.

## Usage

- **Left click** the bar icon: open or close the panel.
- **Right click**: master switch — start all tunnels, or stop all running ones.
- **Middle click**: refresh immediately.
- The bar icon shows a link glyph: bright when all tunnels run, dim when some are stopped, dim and crossed when none run or no tunnels exist, with an `!` badge when any tunnel failed.

Panel keyboard shortcuts:

| Key | Action |
| --- | --- |
| `j` / `k` or arrows | Move the cursor |
| `enter` / `space` | Toggle the selected row (on the hero: master switch) |
| `n` | New tunnel |
| `e` | Edit the selected tunnel |
| `r` | Refresh now |
| `t` | Master switch |
| `R` | Restart the selected tunnel |
| `x` / `Delete` | Delete the selected tunnel (asks to confirm) |
| `tab` | Switch to the neighbouring panel |
| `esc` | Close the panel, or leave the editor |

In the editor, use the mouse or `tab` between fields. The SSH host field is a dropdown of `Host` aliases from `~/.ssh/config`, with the resolved `user@host:port` shown underneath. Configure identity files, ports, and jump hosts as `Host` entries in `~/.ssh/config`; raw `user@host` input is not offered because it bypasses those settings and cannot prompt for a password.

## How it works

- Tunnel definitions live in `~/.config/omarchy-autossh/tunnels.json` (honours `XDG_CONFIG_HOME`), mode `0600`.
- Each tunnel generates `~/.config/systemd/user/omarchy-autossh-<id>.service`:

```ini
[Unit]
Description=Omarchy Autossh Tunnel <name>
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
Environment=AUTOSSH_GATETIME=0
ExecStart=/usr/bin/autossh -M 0 -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 <forwards...> [ -p <port> ] -- <host>
SuccessExitStatus=1
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
```

- Saving a tunnel rewrites its unit, runs `systemctl --user daemon-reload`, enables or disables it to match **Start at login**, and restarts it if it was running. Creating a tunnel with autostart on enables and starts it immediately; editing a stopped tunnel does not start it.
- Deleting a tunnel stops it when running, disables and removes its unit, reloads systemd, and removes it from the config.
- Status combines one `systemctl --user show` call, a local `ss -ltnH` check for `-L`/`-D` listening ports while active, and the last `journalctl --user` line for failed units. No active SSH probes are made; `-R` tunnels rely on systemd state and autossh/SSH exit status.
- `-M 0` with keepalives detects a dead connection after up to `90s`; autossh keeps retrying with `AUTOSSH_GATETIME=0`.

Config shape:

```json
{
  "version": 1,
  "tunnels": [
    {
      "id": "relay-redis",
      "name": "Relay Redis",
      "host": "relay",
      "autostart": true,
      "forwards": [
        { "type": "L", "bind": "127.0.0.1", "port": 6379, "targetHost": "127.0.0.1", "targetPort": 6379 },
        { "type": "R", "bind": "127.0.0.1", "port": 8080, "targetHost": "127.0.0.1", "targetPort": 80 },
        { "type": "D", "bind": "127.0.0.1", "port": 1080 }
      ]
    }
  ]
}
```

`id` is generated from the name and stays fixed when the tunnel is renamed. Config keys are validated in the helper before writing; a corrupt config is reported and never overwritten.

## Testing

```bash
python3 -m unittest discover -s tests
omarchy plugin validate .
```

The helper honours `OMARCHY_AUTOSSH_CONFIG` and `OMARCHY_AUTOSSH_SYSTEMD_DIR` so tests and previews run against isolated fixtures; external commands (`systemctl`, `journalctl`, `ss`, `ssh`) are found on `PATH`, so tests prepend fake binaries. `cleanup` also honours those overrides.

## Plugin ID

The plugin id is `nrtzhou.autossh` (Omarchy reserves the `omarchy.*` namespace). The bar keys layout and per-widget settings by that id; `refreshIntervalSec` (5–3600, default 10) controls how often the helper polls while the shell runs.

## License

MIT — see [LICENSE](LICENSE).
