# 串口传输

`aster deploy` 接受一个已构建的 AST，包内图标和素材随程序一起写入。设备显示接收、安装及结果页。商城的独立资源树由安装接口一并处理；`aster sim --resources` 则用于桌面调试。[安装与升级](https://github.com/hello-myj/aster-firmware/blob/main/docs/package-installation.md)

用 `aster ports` 核对 USB 连接标识和端口，传包前返回桌面。当前固件在 shell 串口上同时提供日志、命令和文件传输。设备报告 `serial=shared` 时，传包、安装和启动复用同一个连接，不能指定另一条控制台。

在 Zephyr 双串口设备上，如果 `--port` 指向仅支持文件传输的 CDC 端口，控制台必须响应 `ASTERPING` 并报告 `serial=shared`。Windows 自动探测其余 COM 口，只选择唯一匹配的控制台。找不到或匹配多个时请显式指定 `--console`。Linux 默认使用板型配置中的控制台。传包前会重新核对两端的板型、CPU、ABI 和所需能力。

```text
aster deploy dist/xtensa/<应用>.ast --target xtensa --port <串口> --run
aster probe --hardware osptek-p4 --port <串口>
aster deploy dist/riscv/<应用>.ast --hardware osptek-p4 --port <串口> --run
aster shell --console <串口> aster sys info
```

上传前关闭占用该口的监视器。指定 `--port` 后只检查该端口。默认的 `auto` 模式跳过不兼容的候选，优先选择共享串口。出现多个兼容板型或多个可用共享串口时，请指定端口。板型 ID 由同一型号的设备共用，无法据此区分两块相同型号、相同 ABI 的设备。

实机部署要求包内含对应架构的 AOT，且固件在握手时报告有效的 `board`。选定板型时必须匹配 `--hardware`，未选定时也会执行包内的 `supported_boards` 限制。每次握手都以设备当前的 `caps` 检查 `requires`。若切换到无屏模式导致缺少 `display`，请恢复显示后重试。重新连接和续传前，SDK 会再次核对已选板型和 ABI。仅含 WASM 的包仍可用于离线校验和模拟器。

在报告 `reuse=1` 的 P4C5 上，可按[串行资源复用](sdk-cli.md#可选的串行资源复用)为 `deploy` 或 `run` 加 `--reuse-assets`。安装仍按完整 AST 预留内存和空间。共享文件和存档不参与复用。

## 传输与续传

ASTERFS 3 使用 512 字节的停等式传输，命令头以单个 LF 结束。设备先写入 `.part`，核对完整文件的长度和 CRC32 后才发布。同一时间只能有一个上传。

设备等待下一帧约 30 秒仍未收齐时，会同步临时文件并用 `RESUME` 报告已保存的字节数。当前源码将帧应答和小包最终确认的默认等待时间调整为 40 秒，为设备同步和回包留出时间。超过 1 MiB 的包在完整文件校验阶段默认等待 120 秒。等待期间请保持连接。

已发布的 SDK 5.0.2 仍按原来的 30 秒等待帧应答，小包末帧等待 15 秒。排查超时时，可以用 `aster --version-json` 核对实际使用的 SDK 和构建标识。FAKE POD S31 的 USB 串口应答修复还需要[对应的固件改动](https://github.com/hello-myj/aster-firmware/blob/main/docs/fakepod-s31-hifi-design.zh-CN.md#usb-串口续传复核)。

收到 `RESUME` 后，SDK 重新核对设备，按设备确认的位置续传。位置允许回退，不能超过已经发送的长度。若串口短写、应答超时或设备回报的进度不一致，SDK 会停止本次上传。请等设备返回命令行后，核对板型、端口和 SD 卡状态再重试。
