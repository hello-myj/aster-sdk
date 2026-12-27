# 配套固件和模拟器

SDK 5.0.3 的当前 ABI 为 5.0.0。开发包记录[固件 5.0.1](https://github.com/hello-myj/aster-firmware/releases/tag/firmware-v5.0.1) 的地址、文件大小和 SHA-256。构建应用无需下载镜像。从 4.x 迁移请参考[服务迁移指南](services.md)。

## 选择固件

| 开发板 | `aster firmware` 可用板名 | 应用目标 | 离线 SD 包 |
| --- | --- | --- | --- |
| 鱼鹰光电 P4C5，P4 v3.x，ST7102 | `osptek-p4` 或 `osptek-p4-st7102` | `riscv` | `aster-sd-5.0.1-riscv.zip` |
| FAKE POD NANO PRO，ESP32-S31 | `fakepod-s31` | `riscv` | `aster-sd-5.0.1-riscv.zip` |
| 立创实战派 ESP32-S3 | `lckfb-s3` 或 `aster.esp32s3.lckfb` | `xtensa` | `aster-sd-5.0.1-xtensa.zip` |

1. `aster firmware list` 列出镜像。应用的 CPU 目标可以相同，固件必须对应具体开发板。
2. `aster firmware download --board lckfb-s3 --output images` 只下载并校验镜像。下载时核对大小和摘要，主源失败时尝试备用源。缺省缓存目录为 Windows 的 `%LOCALAPPDATA%/Aster/components` 或 Linux 的 `~/.cache/Aster/components`。
3. `aster firmware flash --board lckfb-s3 --port PORT` 在校验后从地址 `0x0` 写入完整镜像。请先核实板型、芯片修订版和连接标识，将 `PORT` 替换为实际端口，保存重要数据并保持供电。请勿把应用分区文件当成整机镜像。
4. 使用空白 FAT32 卡时，可按屏幕提示联网初始化或使用[离线 SD 安装指南](https://github.com/hello-myj/aster-firmware/releases/download/firmware-v5.0.1/SD-OFFLINE.md)。已有应用和存档的卡请勿直接覆盖。

## S31 的 USB 接口

FAKE POD S31 的 5.0.1 正式镜像启用 USB 读卡器。自行编译时，源码默认关闭此功能。需要读卡器时请按[板级说明](https://github.com/hello-myj/aster-firmware/blob/firmware-v5.0.1/boards/fakepod_s31/README.md#usb-读卡器)将 `sdkconfig.defaults.usb-storage` 叠加到默认配置。

设备端 Type-C 插头的两个方向分别连接串口和原生 USB。进入读卡器模式后若电脑只识别到串口，请翻转设备端插头。恢复串口部署前，在电脑上安全弹出 SD 卡，等桌面恢复后翻回串口方向，再用 `aster ports` 和 `aster probe --hardware fakepod-s31 --port PORT` 核对设备。

## 初始化商城

固件 5.0.1 使用 [ABI 5 官方入口](https://aster-releases.obs.cn-south-1.myhuaweicloud.com/aster-source-v5.json)。首次发布提供十个字号和商城 0.3.11。已配好资源的设备可能跳过初始化。早期 ABI 5 商城如仍指向旧源，请按[商城升级说明](github-distribution.md#device-maintenance)更新。自定义商城源和原 ABI 4 设备的入口独立管理。

开发时用 `aster ports` 查看 USB 标识。运行 Aster 的设备还可用 `aster probe --hardware lckfb-s3 --port PORT` 核对板型、架构和 ABI。多台同型号设备须另核对连接标识。`firmware flash` 通过镜像记录选择芯片和写入地址，板型和实际接线仍由操作者确认。

## 使用本地模拟器

SDK 5.0.3 没有绑定 ABI 5 桌面二进制。使用[通过 ABI 5 测试的源码](https://github.com/hello-myj/aster-sim/tree/fd04d322ab03a30a9b6b9460622ce92d115fd5c6)，按其说明构建并安装所需的 Node.js、Python 和桌面依赖。将 `ASTER_SIM_ROOT` 设置为受信任的源码目录，例如在 PowerShell 中执行 `$env:ASTER_SIM_ROOT = 'G:\dev\aster-sim'`。Linux 可以执行 `export ASTER_SIM_ROOT="$HOME/dev/aster-sim"`。

执行 `aster sim --help` 检查环境，随后用 `aster sim --profile lckfb-s3 --app path/to/app.ast` 启动。SDK 会先读取模拟器的 `src/sdk-compat.json` 并核对 ABI。`ASTER_SIM_ROOT` 必须指向包含 `src/desktop-cli.js` 和 `src/sdk-compat.json` 的仓库根目录。若未设置，SDK 5.0.3 会报告未指定模拟器二进制。

[开发包使用说明](使用说明.md) · [配套版本与发布](release.md)
