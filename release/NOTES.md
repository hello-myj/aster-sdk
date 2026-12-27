# Aster SDK 5.0.1

本版面向 Windows x64 和 Linux x64，包含 RISC-V 与 Xtensa AOT 编译工具。**应用 ABI 仍为 5.0.0。** 由 SDK 5.0.0 构建的应用可以继续使用。升级 SDK 无需改写应用清单里的 `abi` 和 `abi_min`。

## 相比 5.0.0 的改动

- **直接获取开发板固件。** 开发包固定了[三款 5.0.0 完整镜像](https://github.com/hello-myj/aster-firmware/releases/tag/firmware-v5.0.0) 的版本、大小、主下载地址、备用地址和 SHA256。用 `aster firmware list` 查询，用 `aster firmware download --board lckfb-s3 --output images` 下载。普通应用构建无需联网获取固件。
- **统一板名。** P4C5 可用 `osptek-p4` 或 `osptek-p4-st7102`，立创 S3 可用 `lckfb-s3` 或 `aster.esp32s3.lckfb`，FAKE POD 使用 `fakepod-s31`。SDK 检查板型和芯片是否一致，避免按 CPU 架构误选镜像。
- **减少磁盘读写。** 下载时分块计算 SHA256，超出公布大小立即中止。校验通过后才把独立临时文件移入缓存。主源失败可尝试备用源，校验失败保留原缓存文件。
- **支持本地模拟器。** 将 `ASTER_SIM_ROOT` 指向[匹配的模拟器源码](https://github.com/hello-myj/aster-sim/tree/fd04d322ab03a30a9b6b9460622ce92d115fd5c6)。按模拟器说明准备依赖和桌面核心后执行 `aster sim --help`。启动前检查 ABI。本版不附带桌面模拟器二进制。
- **独立的工具版本号。** 发行文件名和三个 CLI 的 `--version` 标明 SDK 版本。自动化脚本可从 `--version-json` 分别读取 `sdk_version` 和 `abi`。混用不同版本的工具会提示更换成套开发包。

## 安装与升级

核对本页的 `SHA256SUMS.txt`，完整解压到新目录。Windows 自带运行环境，执行 `.\aster.exe --version`。Linux 需要 Python 3.12，执行 `./aster --version`。确认输出包含 `Aster SDK 5.0.1 ABI 5.0.0`。

从 ABI 4.x 迁移时，应用需从源码重编。ABI 5 使用系统、图形、存储、硬件、音视频、网络六个 WASM 入口。应用按架构构建，固件按具体板型选择。完整镜像从 `0x0` 写入，刷写前核对端口、芯片修订和板型并保存重要数据。

## 验证范围

SDK 回归 214 项通过。两个发行包均已解压核验工具链和契约文件，分别构建了 RISC-V 和 Xtensa 示例。三种固件均通过镜像与板型检查，P4C5 和立创 S3 另有实机验证。FAKE POD S31 本轮仅离线验证。

[SDK 源码](https://github.com/hello-myj/aster-sdk/tree/a6c5dcaab9177c67c6e9a616991c2e3a85c0a19f) · [开发包说明](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.1/docs/使用说明.md) · [开发板和模拟器](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.1/docs/development-kit.md) · [空卡离线安装](https://github.com/hello-myj/aster-firmware/releases/download/firmware-v5.0.0/SD-OFFLINE.md)
