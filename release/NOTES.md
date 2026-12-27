# Aster SDK 5.0.3

本版修复串口上传在设备请求续传前提前超时的问题，配套[固件 5.0.1](https://github.com/hello-myj/aster-firmware/releases/tag/firmware-v5.0.1)。**ABI 仍为 5.0.0。** SDK 5.0.0 至 5.0.2 编译的 ABI 5 应用可以继续使用。

## 改动和优化

- 设备收不到下一帧时，约 30 秒后才会同步文件并返回续传位置。SDK 将帧应答和不超过 1 MiB 的包的最终等待时间调整为 40 秒。大包完整校验仍等待 120 秒。
- 改进共享串口上分片应答与日志的识别。检测串口短写、进度前跳和提前返回的成功消息。允许设备报告较低的已保存位置，限制没有进展的重试。
- 更新三款开发板的下载清单与校验值。FAKE POD S31 的 USB 串口漏回 `ACK` 由固件 5.0.1 修复，S31 正式镜像同时开启 USB 读卡器。鱼鹰 P4C5 使用 P4 v3.x 版本。立创实战派 S3 使用 Xtensa 包。
- 同步[应用开发手册](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.3/docs/app-development.md)、[开发 Skill](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.3/.agents/skills/aster-app-development/SKILL.md)、[串口传输说明](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.3/docs/serial-console-transfer.md)和 [Windows 多版本检查](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.3/docs/windows-tools.md#核对默认命令)。

## 安装和核对

从本页下载匹配平台的压缩包，对照 `SHA256SUMS.txt` 校验后完整解压到新目录。不要混合不同版本的命令、工具链和运行环境。

- Windows x64，在解压的 SDK 目录执行 `.\aster.exe install --add-path`。新开 PowerShell，用 `Get-Command aster -All` 和 `where.exe aster` 核对命令顺序。
- Linux x64，准备 Python 3.12，在 SDK 目录执行 `./aster install` 和 `source ./env.sh`。

运行 `aster --version-json`，确认 `sdk_version` 为 `5.0.3`、`abi` 为 `5.0.0`、构建标识以 `2e9399afdedb` 开头。用 `aster firmware list` 核对三款 5.0.1 固件。完整使用说明和 Skill 分别位于包内 `docs/` 和 `.agents/skills/aster-app-development/`。

## 验证

229 项 SDK 测试通过。Windows 和 Linux 安装包均在解压后核对了 35 个工具文件、42 份文档和 42 项契约文件，分别完成四个独立示例的构建和验包。两种包内的发送程序均通过 13 项串口回归。S31 实机在使用修复后的发送端和固件时，两份大包均一次传完。故意漏发末尾 56 字节后可只补发缺失部分。

[构建源码](https://github.com/hello-myj/aster-sdk/tree/922ba4fe6cf9a2b8b385404f06ca86f253a524ca) · [开发板和模拟器](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.3/docs/development-kit.md) · [上一版 5.0.2](https://github.com/hello-myj/aster-sdk/releases/tag/sdk-v5.0.2)
