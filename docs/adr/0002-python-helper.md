# 配置与 systemd 逻辑放进 Python helper，QML 只做界面

插件目录内提供一个仅用标准库的 Python helper，负责配置读写、校验、systemd 单元生成、`systemctl` 调用与状态汇总；QML 通过 `Process` 以 JSON 协议调用它，只负责渲染与键盘交互。校验、单元转义和外部命令组合属于信任边界，集中在一个可用 fixture 独立测试的进程里比散在 QML/JS 中更可靠。

## Considered Options

- 纯 QML/JS：不引入 Python，但文件写入、校验、单元转义和外部命令结果解析都要用 JS 重写，脱离 QML 测试困难。
- bash + jq helper：依赖 jq 且复杂校验/错误处理更脆。

## Consequences

- 插件运行依赖 `python3`（本机已安装，`superwhisper.panel` 也采用同一模式）。
- helper 支持环境变量覆盖配置路径与单元目录，测试和 `omarchy agent look plugin` 可以用隔离 fixture 运行，不碰真实配置。
