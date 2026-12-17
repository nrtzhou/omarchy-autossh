# Omarchy Autossh

Omarchy bar plugin for autossh: see every tunnel's state, start/stop/restart, and create, edit, or delete tunnels from a keyboard-driven panel styled after Omarchy's Tailscale widget.

## Requirements

- Omarchy's Quickshell desktop (`qs.Commons` and `qs.Ui`)
- `autossh` (`/usr/bin/autossh`)
- `python3` (standard library only; the helper runs with `python3 -I -B`)
- A running `systemd --user` manager

SSH hosts are resolved by OpenSSH, so identity files, ports, and jump hosts come from `~/.ssh/config`. Keys protected by a passphrase cannot be unlocked interactively by a `systemd --user` unit and are out of scope.

## Install

```bash
omarchy plugin add https://github.com/nrtzhou/omarchy-autossh.git --enable
omarchy plugin validate ~/.config/omarchy/plugins/nrtzhou.autossh
```

For development, link the checkout in place:

```bash
ln -sfn "$PWD" ~/.config/omarchy/plugins/nrtzhou.autossh
omarchy-shell shell rescanPlugins
omarchy plugin enable nrtzhou.autossh --section right
```

Saving a file under the plugin folder reloads it in the running shell. Run `omarchy agent look plugin .` to render the bar widget without touching the bar.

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

In the editor, use the mouse or `tab` between fields. The SSH host field suggests aliases from `~/.ssh/config` and also accepts `user@host` or `host:port` / `user@host:port`.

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

The helper honours `OMARCHY_AUTOSSH_CONFIG` and `OMARCHY_AUTOSSH_SYSTEMD_DIR` so tests and previews run against isolated fixtures; external commands (`systemctl`, `journalctl`, `ss`, `ssh`) are found on `PATH`, so tests prepend fake binaries.

## Plugin ID

The plugin id is `nrtzhou.autossh` (Omarchy reserves the `omarchy.*` namespace). The bar keys layout and per-widget settings by that id; `refreshIntervalSec` (5–3600, default 10) controls how often the helper polls while the shell runs.
