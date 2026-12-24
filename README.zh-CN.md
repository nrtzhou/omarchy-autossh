# Omarchy Autossh

[English](README.md)

Omarchy 栏上的 autossh 插件：以仿照 Omarchy 内置 Tailscale 小组件的键盘驱动面板，查看每条隧道的状态、启动/停止/重启，以及新建、编辑或删除隧道。

![Autossh 面板](preview.png)

## 依赖

- Omarchy 的 Quickshell 桌面（`qs.Commons` 与 `qs.Ui`）
- `autossh`（`/usr/bin/autossh`）
- `python3`（仅用标准库；helper 以 `python3 -I -B` 运行）
- 正在运行的 `systemd --user` 管理器

SSH 主机从 `~/.ssh/config` 的 `Host` 别名中选择，身份文件、端口和跳板主机都交给 OpenSSH 解析。仅密码认证的主机不在支持范围内：autossh 运行在 `systemd --user` 下没有终端可输入密码；带 passphrase 的密钥也无法交互解锁。

## 安装

```bash
omarchy plugin add https://github.com/nrtzhou/omarchy-autossh.git --enable
omarchy plugin validate ~/.config/omarchy/plugins/nrtzhou.autossh
```

`omarchy plugin add` 会把仓库 clone 到 `~/.config/omarchy/plugins/nrtzhou.autossh`，校验 `manifest.json`，并拒绝使用已被占用的插件 id。带 `--enable` 时会交互式询问栏位置；非交互安装可加 `--yes`，使用 manifest 的 `defaultSection`（`right`）。开发时也可以改为原地软链接：

```bash
ln -sfn "$PWD" ~/.config/omarchy/plugins/nrtzhou.autossh
omarchy-shell shell rescanPlugins
omarchy plugin enable nrtzhou.autossh --section right
```

保存插件目录下的文件会在运行中的 shell 内重新加载。运行 `omarchy agent look plugin .` 可在不触碰栏的情况下渲染栏图标。

## 更新与停用

```bash
omarchy plugin update nrtzhou.autossh
omarchy plugin disable nrtzhou.autossh
omarchy plugin enable nrtzhou.autossh --section right
```

- **更新**会拉取 `origin HEAD`，只允许 fast-forward（本地有修改时会拒绝），重新校验插件并在校验失败时回滚，然后重载 shell 插件。隧道定义与 systemd 单元都在插件目录之外，更新不会改动它们。已生成的单元是自包含的；更新 helper 不会自动重写旧单元，直到该隧道再次保存。
- **停用**会卸载栏组件并停止轮询；正在运行的 systemd 单元和配置文件保持不变。**启用**会把组件恢复回来。

## 卸载与清理

Omarchy 没有卸载钩子：`omarchy plugin remove nrtzhou.autossh` 只会停用并删除插件目录（或软链接），**不会**停止或删除 `~/.config/systemd/user/omarchy-autossh-*.service` 中生成的单元，也不会删除 `~/.config/omarchy-autossh/tunnels.json`。这些单元刻意保持自包含，以便插件被停用或删除后隧道仍能继续运行。

要干净卸载，请在 helper 仍存在时先移除插件管理的单元与配置，再删除插件：

```bash
python3 -I -B ~/.config/omarchy/plugins/nrtzhou.autossh/autossh_helper.py cleanup
omarchy plugin remove nrtzhou.autossh --yes
```

`cleanup` 会停止所有活跃的插件管理单元，停用并删除配置与用户单元目录中由本插件生成的 `omarchy-autossh-*.service`（包括配置里已不存在的孤儿单元），执行 `systemctl --user daemon-reload`，删除 `tunnels.json`，并在配置目录为空时删除该目录。不带本插件生成标记的单元会被跳过并报告。若停止或停用失败，该单元与 `tunnels.json` 都会保留，以便继续停止或恢复隧道；保存与删除隧道时也拒绝改动非本插件生成的单元。它输出单个 JSON 对象，例如 `{"ok":true,"removed":["relay-redis"],"configRemoved":true,"errors":[]}`；任何一步失败都以退出码 1 结束。先在面板里逐条删除所有隧道也能等效清理单元；之后再运行 `cleanup` 可一并删除配置文件。

如果插件目录已经被删除，可手动清理：

```bash
systemctl --user list-unit-files 'omarchy-autossh-*'
systemctl --user disable --now omarchy-autossh-*.service
rm -f ~/.config/systemd/user/omarchy-autossh-*.service
systemctl --user daemon-reload
rm -rf ~/.config/omarchy-autossh
```

只有当列表输出中确实存在匹配单元时，才运行通配符单元命令。手动清理后重新启用插件时，配置会从空开始。

## 使用

- **左键**栏图标：打开或关闭面板。
- **右键**：总开关——启动全部隧道，或停止全部运行中的隧道。
- **中键**：立即刷新。
- 栏图标使用链路符号：全部运行时高亮，部分停止时变暗，全部停止或未配置时变暗并加斜杠，任一隧道失败时叠加 `!` 徽标。

面板键盘快捷键：

| 按键 | 操作 |
| --- | --- |
| `j` / `k` 或方向键 | 移动光标 |
| `enter` / `space` | 切换选中行（在顶部标题区：总开关） |
| `n` | 新建隧道 |
| `e` | 编辑选中的隧道 |
| `r` | 立即刷新 |
| `t` | 总开关 |
| `R` | 重启选中的隧道 |
| `x` / `Delete` | 删除选中的隧道（会要求确认） |
| `tab` | 切换到相邻面板 |
| `esc` | 关闭面板，或退出编辑器 |

编辑器中可用鼠标或在字段间按 `tab`。SSH 主机字段与转发类型一样是下拉框，列出 `~/.ssh/config` 中的 `Host` 别名，并在下方显示解析后的 `user@host:port`。身份文件、端口和跳板主机请配置在对应的 `Host` 条目中；不提供裸 `user@host` 输入，因为它会绕过这些设置且无法提示输入密码。

## 工作原理

- 隧道定义保存在 `~/.config/omarchy-autossh/tunnels.json`（遵循 `XDG_CONFIG_HOME`），权限 `0600`。
- 每条隧道生成 `~/.config/systemd/user/omarchy-autossh-<id>.service`：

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

- 保存隧道会重写其单元、执行 `systemctl --user daemon-reload`、按**登录时启动**启用或停用，并在它原本运行时重启它。新建且开启自启的隧道会立即启用并启动；编辑已停止的隧道不会启动它。
- 删除隧道时，若正在运行会先停止，再停用并删除其单元，重载 systemd，并从配置中移除。
- 状态汇总来自一次 `systemctl --user show` 调用、对运行中的 `-L`/`-D` 转发通过本地 `ss -ltnH` 检查监听端口，以及失败单元的最近一行 `journalctl --user`。不会主动发起 SSH 探测；`-R` 隧道依赖 systemd 状态与 autossh/SSH 退出状态。
- `-M 0` 配合 keepalive 最多约 `90s` 发现断线；`AUTOSSH_GATETIME=0` 让 autossh 持续重试。

配置结构：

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

`id` 由名称生成，重命名隧道时保持不变。配置键在写入前由 helper 校验；配置损坏时会报告错误，且不会被覆盖。

## 测试

```bash
python3 -m unittest discover -s tests
omarchy plugin validate .
```

helper 支持 `OMARCHY_AUTOSSH_CONFIG` 与 `OMARCHY_AUTOSSH_SYSTEMD_DIR`，因此测试与预览可以针对隔离夹具运行；外部命令（`systemctl`、`journalctl`、`ss`、`ssh`）从 `PATH` 查找，所以测试会把假二进制放到 `PATH` 前面。`cleanup` 同样遵循这两个覆盖变量。

## 插件 ID

插件 id 为 `nrtzhou.autossh`（`omarchy.*` 命名空间由 Omarchy 保留）。栏布局与单组件设置都以该 id 为键；`refreshIntervalSec`（5–3600，默认 10）控制 shell 运行期间 helper 的轮询间隔。
