# Omarchy Autossh 实施方案

供审计。插件 id：`nrtzhou.autossh`。范围只包含 autossh：不管理 SSH 密钥、ssh-agent、独立 SSH 主机入口或外部 AuthSSH 平台。

## 1. 目标

- 在 Omarchy bar 放一个托盘插件，风格与交互对齐内置 Tailscale 面板（`Panel` + `BarIconButton` + `KeyboardPanel` + `ShellIpc`）。
- 集中查看并管理 autossh 隧道：状态、启停/重启、自启切换、新建/编辑/删除、总开关。
- 每条隧道由插件维护定义，生成并控制 `systemd --user` 单元，无需 root。
- 状态包含 systemd 状态、失败时最近一条日志、以及本地 `-L/-D` 端口是否在监听。

非目标：SSH 密钥/passphrase 管理、ssh config 编辑、非 systemd 的 `autossh -f` 进程接管、root 级 system 单元、autossh `-M` 监控端口模式、桌面通知。

## 2. 文件结构

```
manifest.json            # id: nrtzhou.autossh, kinds: ["bar-widget"], entryPoints.barWidget: Panel.qml
Panel.qml                # bar 图标 + KeyboardPanel + 列表页 + ShellIpc
TunnelEditor.qml         # 新建/编辑表单（名称、SSH 主机建议、自启、多条转发）
TunnelIcon.qml           # 自绘 bar 图标，状态着色/斜杠/警示徽标
Service.qml              # 轮询、动作队列、乐观状态、helper 调用
autossh_model.py         # 纯模型：校验、配置读写、单元生成、ssh config 解析
autossh_helper.py        # 运行时入口：systemd/ss/journalctl/ssh 调用、状态汇总、CLI
i18n/en.json             # 英文（回退基准）
i18n/zh-CN.json          # 简体中文
i18n/zh-TW.json          # 繁体中文
tests/test_helper.py     # helper 单测 + fake PATH 集成测试
README.md                # 安装、依赖、快捷键、限制
GLOSSARY.md
docs/adr/
docs/plan.md
```

不引入 `Model.js`：解析逻辑在 helper，QML 只保留格式化/显示函数。

## 3. 隧道定义与配置

位置：`$XDG_CONFIG_HOME/omarchy-autossh/tunnels.json`（默认 `~/.config/omarchy-autossh/tunnels.json`），权限 `0600`，原子写入（临时文件 + rename）。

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

规则：

- `id`：不可变 slug，`^[a-z0-9][a-z0-9-]{0,39}$`，由 `name` 生成；冲突时追加 `-2`、`-3`。决定单元名 `omarchy-autossh-<id>.service`。
- `name`：非空，≤ 64 字符，可编辑，不参与单元名。
- `host`：SSH 主机，`~/.ssh/config` 主机别名或 `user@host`；禁止空白、控制字符、以 `-` 开头，长度 ≤ 255。显示时可用 `ssh -G -- <host>` 解析实际 hostname/user/port（仅展示，不写回）。
- `autostart`：布尔，控制单元 enable/disable。
- `forwards`：至少一条。`type` 为 `L`/`R`/`D`；`port`/`targetPort` 为 1–65535 整数；`bind` 可空（空则不写监听地址，沿用 ssh 默认回环）；`targetHost` 仅 L/R 必填。主机/绑定地址只接受主机名、IPv4 或方括号 IPv6，禁止空白、控制字符、以 `-` 开头。表单与 helper 双重校验。
- 配置文件损坏或版本不认识时：不覆盖原文件，`status` 返回错误供面板显示，保存操作拒绝写入。

## 4. systemd 用户单元

每条隧道生成 `~/.config/systemd/user/omarchy-autossh-<id>.service`：

```ini
[Unit]
Description=Omarchy Autossh Tunnel <name>
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
Environment=AUTOSSH_GATETIME=0
ExecStart=/usr/bin/autossh -M 0 -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 <forwards...> -- <host>
SuccessExitStatus=1
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
```

- 转发参数：`-L [bind:]port:targetHost:targetPort`、`-R [bind:]port:targetHost:targetPort`、`-D [bind:]port`，顺序按配置列表。
- 所有参数经 systemd 参数转义（引号/反斜杠/`%` 等）；`<host>` 放在 `--` 后，`-L/-R/-D` 在 `--` 前。helper 全程用 argv 列表调用子进程，不拼 shell 字符串。
- `AUTOSSH_GATETIME=0` 让 autossh 在首次连接失败时也继续重试，适合登录/开机早期网络未就绪；`SuccessExitStatus=1` 避免 autossh 收到 SIGTERM 以 1 退出时把手动停止记成 failed。
- 生命周期：
  - 新建：写配置 + 写单元 + `systemctl --user daemon-reload`；`autostart=true` 时 `enable` 并立即 `start`，`false` 时保持 inactive。
  - 编辑：重写单元 + `daemon-reload`；若此前为 active 则 `restart`，否则不启动。
  - 删除：若 active 先 `stop`，`disable`，删除单元文件，`daemon-reload`，从配置移除。
  - 自启切换：只 `enable`/`disable`，不改变运行状态。
  - 单条启停/重启：`start`/`stop`/`restart`；`start` 前先 `reset-failed`（失败计数不挡手动恢复）。
  - 总开关：启动/停止所有已定义隧道，不修改 `autostart` 标记。
- 编辑或删除活跃隧道时，配置文件先通过校验，再写配置与单元；系统命令失败时把错误返回面板，不假装成功。

## 5. Helper 协议

调用方式：`python3 -I -B <pluginDir>/autossh_helper.py <command> [args...]`（`-I` 隔离环境，`-B` 不写 `__pycache__`；helper 通过 `importlib` 加载同目录的 `autossh_model.py`）。所有命令 stdout 输出单个 JSON 对象，退出码 0/1；失败形如 `{"ok":false,"error":"..."}`，错误文本截断 ≤ 140 字符并去除控制字符。

测试/预览用环境变量覆盖（默认走 XDG 路径）：
- `OMARCHY_AUTOSSH_CONFIG`：配置文件路径
- `OMARCHY_AUTOSSH_SYSTEMD_DIR`：单元目录（默认 `$XDG_CONFIG_HOME/systemd/user`）
- 外部命令（`systemctl`、`journalctl`、`ss`、`ssh`）通过 `PATH` 查找，测试时前置 fake bin 目录。

命令：

| 命令 | 作用 |
|---|---|
| `status [--full]` | 返回配置隧道、单元状态、自启状态、监听检查、失败日志摘要、汇总计数。`--full` 额外带主机解析信息（面板打开时用） |
| `hosts` | 解析 `~/.ssh/config` 的 `Host` 条目（跳过通配符与 `*`，支持 `Include`，限制数量与文件大小），返回别名列表及 `ssh -G` 摘要 |
| `save <json>` | 新建或更新一条隧道（按 `id` 是否存在判断）；返回 `{"ok":true,"tunnel":{...},"status":{...}}` |
| `delete <id>` | 删除隧道并清理单元；返回最新 status |
| `action <id> <start\|stop\|restart>` | 单条操作 |
| `all <start\|stop>` | 总开关 |

`status` 实现：

- 一次 `systemctl --user show -p Id,ActiveState,SubState,Result,UnitFileState -- <units...>` 取全部单元状态（无隧道则不调用）。
- 一次 `ss -ltnH` 取本地监听表，对 active 隧道的每条 L/D 转发检查对应端口是否监听（`listenOk`；无本地转发或非 active 为 `null`）。只做端口存在性检查，不主动发起 SSH 连接。
- 只对有状态为 `failed` 的单元调用 `journalctl --user -u <unit> -n 1 --no-pager -o cat` 取最近错误行。
- 每个外部命令设置超时（如 3s）；超时/不可用返回结构化错误或 `unknown` 状态，不抛栈。
- `ssh -G -- <host>` 仅在 `--full` 或 `hosts` 时按需调用，带超时并缓存本次调用结果；host 必须已通过校验。

## 6. QML 面板

**manifest**：`id: "nrtzhou.autossh"`，`name: "Autossh"`，`entryPoints.barWidget: "Panel.qml"`，`barWidget` 分类 `Network`、`defaultSection: "right"`、`allowMultiple: false`；设置项 `refreshIntervalSec`（integer，5–3600，步长 5，默认 10）。

**Bar 图标**：
- 左键开/关面板；右键总开关（全部运行中则全部停止，否则全部启动）；中键立即刷新。
- `TunnelIcon.qml` 自绘单色图标，不引入外部素材或字体依赖（随仓库 MIT）：两个端点圆点由一条水平连接杆相连，即网络拓扑里“点对点隧道”的最小符号；只用 `Rectangle` 基础图元，16–24px 仍清晰，颜色跟随主题。
- 几何（按 `iconSize` 等比缩放，参照 `TailscaleIcon.qml`）：
  - 画布 `iconSize × iconSize`；节点直径 `d = max(4, round(iconSize × 0.28))`，左右各一、垂直居中；
  - 连接杆高 `max(2, round(iconSize × 0.13))`、圆角、位于节点下层，连接两节点中心；
  - 关闭斜杠线宽 `max(2, round(iconSize × 0.14))`、圆角，从左上到右下，长度 `iconSize × 1.22`；
  - 失败徽标：右下角直径 `max(7, iconSize × 0.42)` 的 `urgent` 圆，内 `!` 与 `Commons.Color.popups.background` 1px 描边（沿用 `TailscaleIcon` 做法）。
- 状态：全部运行 = 正常前景色；部分运行 = 调暗前景色（无斜杠）；全部停止/未配置 = 调暗前景色 + 斜杠；任一失败 = 按运行状态着色并叠加 `urgent` 警示徽标。Tooltip 显示 `n/m running`（用 `Commons.I18n.formatNumber`）。

**面板**（`KeyboardPanel`，宽 380、高上限 560，懒加载内容，Flickable 滚动）：
- 列表页：
  - Hero：标题 `Autossh`（或 i18n 名称）、meta「n/m 运行中」/「未配置隧道」、总开关 `ToggleSwitch`（全部运行才为开，busy 时禁用）。
  - 错误条：最近一次操作错误（`Text.PlainText`，urgent 色）。
  - 隧道区：`PanelSectionHeader`；每行 `CursorSurface`：状态字形/色点、名称、副标题（SSH 主机 + 转发摘要）、行内 `PanelActionButton`（启停、重启、编辑）；失败行显示截断后的最近错误行。编辑激活中时显示 loading 指示。
  - 空状态提示 +「新建隧道」入口（`n`）。
  - 页内操作：保存/删除后显示结果并刷新状态。
- 编辑页（drill-down，类似 `superwhisper.panel` 的设置页）：
  - 名称 `TextField`。
  - SSH 主机 `TextField` + 别名建议列表：`hosts` 返回的 `~/.ssh/config` 别名按输入过滤，可点选或回车填入，也可自由输入 `user@host`；不合法时显示行内错误。
  - 自启 `ToggleSwitch`。
  - 转发规则列表：每条含类型（L/R/D 选择器）、绑定地址（可空）、端口；L/R 另有目标主机与目标端口；删除按钮；`+ 添加转发规则`。表单校验失败时不调用 helper。
  - 保存 / 取消；编辑现有隧道时提供删除（二次确认后调用 `delete`）。
- 键盘：`j/k`/方向键移动，`enter/space` 激活当前行（列表行=启停，Hero=总开关）；`n` 新建，`e` 编辑选中隧道，`r` 刷新，`t` 总开关，`R` 重启选中隧道，`esc` 关闭/返回；在编辑页 `esc` 取消。操作进行中按 id 禁用重复触发，并在成功后立即刷新。
- 轮询：`refreshIntervalSec` 定时调用 `status`；面板打开时立即 `status --full`；重叠请求跳过；15s watchdogs 终止卡死的 helper 进程。只读项目不启动计时器（无隧道时空闲轮询仍保留刷新间隔，开销为单次 helper 调用）。
- 主题/动效/安全：全部使用 `Style.*`、`Commons.Color.*`、`Style.duration`、`Style.easeOut`；无自绘动画；所有动态文本 `textFormat: Text.PlainText`，命令输出/日志经 helper 截断并在 QML 侧作为纯文本显示；`ShellIpc` 暴露 `open/close/toggle/refresh` 与 `up/down/status` 供后续热键使用；`Translations` 组件读取 `i18n/`，跟随语言切换实时更新。

## 7. 测试与验收

**helper 单测**（`tests/test_helper.py`，`python3 -m unittest`，临时目录 + fake `systemctl`/`journalctl`/`ss`/`ssh`）：
- 校验：非法 id/name/host/port/bind/target；`-oProxyCommand=...`、换行、空格、引号、`;`、`%` 等注入/转义输入被拒绝或安全转义。
- 单元生成：L/R/D 多条转发的 `ExecStart`、`--`、systemd 转义、`Environment`、`Restart` 等逐字段断言。
- 配置读写：原子写入、id 冲突后缀、损坏 JSON/未知版本拒绝覆盖、删除清理、默认 autostart。
- 生命周期 fake-PATH 集成：新建/编辑/删除/自启切换/启停/总开关触发的 `systemctl` argv 顺序与单元文件变化；active 编辑触发 restart、inactive 不启动；失败命令返回结构化错误。
- 状态解析：多单元 `systemctl show`、failed 日志截断、`ss -ltnH` 端口匹配（含 IPv4/IPv6/绑定地址）、缺失单元/超时/命令不存在降级为 unknown。
- hosts：Host 解析、通配符跳过、Include、大小/数量上限、`ssh -G` 摘要与失败降级。

**QML 检查**：
- `omarchy plugin validate .`
- `omarchy agent look plugin .`：空配置（空状态）、fixture 配置 + fake PATH 下的 active/partial/failed/全部停止状态各渲染一次，确认无 QML 错误、图标四态（正常/调暗/斜杠/警示徽标）与布局/主题正确。
- 检查 `Text.PlainText` 覆盖所有动态文本（含失败日志、主机名、名称）。

**真实集成 smoke**（实施最后，使用临时测试隧道并清理）：
- `systemd-analyze --user verify <unit>` 或等效检查生成的单元语法。
- 用 `relay` 主机创建一条临时 `-L` 隧道（本地未占用端口），确认 helper `status` 显示 active、端口监听、面板显示正确；停止、删除并确认单元文件移除、`daemon-reload` 后单元消失。若远端不可达，则降级为 fake PATH 验收并说明未做真实连接测试。

**验收对应**：Q1 仅 autossh；Q2/Q8 自管配置 + 每隧道独立 systemd user 单元；Q3 面板完整 CRUD；Q4 L/R/D 多转发；Q5 默认自启可切换；Q6 systemd 状态 + 错误日志 + 本地端口检查；Q7 Python helper；Q9 id/路径；Q10 固定安全参数；Q11 别名下拉+自由输入。

## 8. 实施顺序

1. `manifest.json` + `autossh_helper.py`（配置模型/校验/单元生成/纯逻辑）+ 单测。
2. helper 状态与动作（systemctl/journalctl/ss/ssh 集成 + fake PATH 测试）。
3. `Panel.qml`、`TunnelIcon.qml`、i18n；离屏渲染各状态并修正。
4. `README.md`；真实 systemd smoke；`omarchy plugin validate` 与 `omarchy agent look plugin` 收尾。安装方式写入 README：`omarchy plugin add https://github.com/nrtzhou/omarchy-autossh.git --enable`（不执行推送，除非用户要求）。

## 9. 风险与限制

- `-M 0` 依赖 keepalive，断线最长约 `ServerAliveInterval × ServerAliveCountMax`（90s）后才被 ssh 发现并重连。
- `-R` 远程转发无法在本地可靠验证，只能依赖 systemd 单元状态与 autossh/ssh 退出。
- 运行时依赖 `python3`（本机 3.14；插件目录可能只读，因此用 `-B` 不写 pycache）。
- 手工修改生成的 `.service` 会在下次保存被覆盖；配置文件损坏时拒绝保存，避免数据丢失。
- 带 passphrase 的密钥在 systemd 用户单元下无法交互输入，不在 v1 范围；README 说明。
- 每个 bar 实例（多显示器）各自轮询状态、操作汇入同一组 systemd 单元；与 Tailscale 插件模式一致。
