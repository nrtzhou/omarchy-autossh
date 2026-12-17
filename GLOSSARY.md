# Omarchy Autossh

Omarchy 托盘插件，用来集中管理 autossh 维持的 SSH 隧道。

## Language

**隧道 (Tunnel)**:
一条由 autossh 维持、连接一个 **SSH 主机**、按一组 **转发规则** 转发流量的持久连接。
_Avoid_: 会话, 连接（单独使用）

**转发规则 (Forward)**:
**隧道** 中一条端口转发，类型为 `-L` 本地转发、`-R` 远程转发或 `-D` 动态转发，由监听端与目标端组成。
_Avoid_: 端口映射, rule

**SSH 主机 (SSH Host)**:
**隧道** 连接的目标，可以是 **主机别名**，也可以是显式的 `user@host`。
_Avoid_: 服务器, server

**主机别名 (Host Alias)**:
`~/.ssh/config` 中一个 `Host` 条目，由 OpenSSH 解析出实际地址、端口、身份文件与跳板设置。
_Avoid_: host name, 别名主机

**自启 (Autostart)**:
**隧道** 是否在用户登录后自动运行的设置。
_Avoid_: 开机启动, enable（单独使用）
