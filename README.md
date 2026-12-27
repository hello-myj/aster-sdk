# Aster SDK

[SDK 5.0.3 下载与发布说明](https://github.com/hello-myj/aster-sdk/releases/tag/sdk-v5.0.3) · [固件 5.0.1](https://github.com/hello-myj/aster-firmware/releases/tag/firmware-v5.0.1) · [开发板和本地模拟器](docs/development-kit.md) · [开发 Skill](.agents/skills/aster-app-development/SKILL.md)

当前 ABI 为 5.0.0，CPU 目标为 `xtensa`（ESP32-S3）和 `riscv`（ESP32-P4、ESP32-S31）。应用包含 `<aster/aster.h>`，调用 `aster_*` C 接口。SDK 按系统、存储、硬件、图形、媒体和网络六个服务域选择 WASM 入口。应用只需导入实际用到的域。

运行 `aster --version-json` 可分别查看工具版本 `sdk_version` 与应用契约 `abi`。**SDK 5.0.0 至 5.0.2 构建的 ABI 5 应用可继续使用。** 从 ABI 4.x 迁移时，先把 `app.toml` 的 `[app]` 更新为 `abi = "5.0.0"`、`abi_min = "5.0"`，再从源码重新生成依赖库、WASM、AOT 和安装包。只改版本字段无法更新导入表。见[迁移步骤、服务域路由与实时 PCM](docs/services.md)。

从[开发包使用说明](docs/使用说明.md)选择源码或便携包，再从 [APP 开发手册](docs/app-development.md)查询接口、权限和最低 ABI。每个示例 README 列出其清单声明的启动条件。

SDK 5.0.3 改进[串口续传](docs/serial-console-transfer.md#传输与续传)和进度校验。固件 5.0.1 修复 FAKE POD S31 的 USB 串口应答丢失问题，S31 正式镜像同时启用 [USB 读卡器](docs/development-kit.md#s31-的-usb-接口)。

## 初始化设备

`aster firmware list` 列出固件 5.0.1 的三款开发板完整镜像。先确认具体板型、芯片修订和实际端口。应用构建和安装无需更新固件。新卡可按设备提示联网初始化，也可从[固件 Release](https://github.com/hello-myj/aster-firmware/releases/tag/firmware-v5.0.1) 获取匹配的离线 SD 包。切勿把空卡包直接覆盖到有存档的卡上。

ABI 5 官方源是 [aster-source-v5.json](https://aster-releases.obs.cn-south-1.myhuaweicloud.com/aster-source-v5.json)，首次发布提供商城 0.3.11 和十份字体。ABI 4 设备继续使用原有入口。开发者可查阅[本地初始化服务](docs/setup-server.md)、[静态分发与自托管](docs/github-distribution.md)和[商城发布清单](https://github.com/hello-myj/aster-releases/blob/main/publication-abi5.json)。

## 桌面调试

SDK 5.0.3 没有绑定 ABI 5 桌面二进制。先按[配套组件](docs/development-kit.md#使用本地模拟器)构建模拟器源码并设置 `ASTER_SIM_ROOT`。使用 `aster sim --profile osptek-p4 --app my-app` 或 `aster sim --profile lckfb-s3 --app my-app` 启动已构建的工程。模拟器运行 WASM，AOT 性能和设备能力需上板验证。

## 设备回归

[离线诊断](docs/diagnose.md)可从串口记录和回放结果中提取带行号的 JSON 报告，便于定位复位、回调超时、异常退出和内存变化。

[串口触摸与 JSON 回放](docs/touch-replay.md)需要启用触摸注入的开发固件。设备与应用身份检查通过后，命令会逐步记录实际触点、耗时和检查点。另有[七个 P4C5 服务探针](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.3/experimental/services/README.md)，涵盖低内存、权限、流式音频、异常终止和重开。

## 选择 APP 架构

立创 ESP32-S3 实战派使用 `xtensa`，鱼鹰光电 P4C5 和 FAKE POD NANO PRO 使用 `riscv`。同一工程按需为每个架构构建 AOT 包。日常执行 `aster build` 即可使用项目的 `[sdk].target`。相同架构和 AOT 配置的新板可以直接使用架构包。设备每次启动 APP 时检查所需能力，已有脚本可继续用 `--hardware` 作为已知板型的架构简称。专用 APP 可在 `[app].supported_boards` 列出允许启动的板型 ID，用 `aster verify 文件.ast` 查看。命令及产物路径见[开发包使用说明](docs/使用说明.md)。

## 安装

**Linux 便携包**需要系统 Python 3.12。在完整解压后的目录运行 `./aster install` 和 `source ./env.sh`。

**Linux 源码仓库**需要独立安装依赖和编译器，命令如下。

```bash
./bin/aster install --add-path
source ./env.sh
```

**Windows x64 便携包**自带运行环境和两套 AOT 编译器。在完整解压后的目录执行以下命令。

```powershell
.\aster.exe install --add-path
. .\env.ps1
aster --version-json
```

若仍显示旧版，请按 [Windows 版本检查](docs/windows-tools.md#核对默认命令)确认命令路径。

## 创建和运行

```text
aster doctor
aster init my-game --template swipe-game --id com.example.mygame --target xtensa
cd my-game
aster build
aster verify dist/xtensa/com.example.mygame.ast --target xtensa
```

`hello` 是最小示例，`swipe-game` 带滑动和音效，`scene-list` 是滚动设置页。输出在项目的 `build/xtensa/` 和 `dist/xtensa/`。设备只运行 AOT。`--no-aot` 只用于模拟器和主机测试。

在立创 S3 上部署前，查看端口和 USB 标识，将 `PORT` 换成确认的实际端口。先核对探测返回的板型和 ABI，再执行最后一条命令。

```text
aster ports
aster probe --hardware lckfb-s3 --port PORT
aster deploy dist/xtensa/com.example.mygame.ast --hardware lckfb-s3 --port PORT --run
```

握手返回 `serial=shared` 时，日志、安装和启动使用同一个串口。上传前关闭占用该口的监视器。

在 SDK 根目录批量编译示例，产物写入 SDK 的 `dist/xtensa/`。执行 `aster build apps/项目名 --target xtensa` 时，产物放在对应示例自己的 `dist/xtensa/` 目录。

```bash
aster build --all --target xtensa --aot
```

## 能力

在 `app.toml` 声明 `requires` 和 `permissions`。运行时用 `aster_system_has_feature()` 和 `aster_display_get_info()` 查询能力和屏幕尺寸。

- Wi-Fi：`requires = ["wifi"]`，`permissions = ["wifi"]`，见 [docs/wifi.md](docs/wifi.md)。
- TCP/UDP：见 [docs/network.md](docs/network.md)。
- HTTP：见 [docs/http.md](docs/http.md)。
- 时间：见 [docs/time.md](docs/time.md)。
- 实时 PCM 输出需要 `audio-out` 能力和 `pcm` 权限。鱼鹰 P4C5 的配置、写入与排空示例见[服务调用指南](docs/services.md)。
- 相机采集和麦克风录音分别需要 `camera`、`mic` 权限，参见[相机预览](docs/app-development.md#相机)和[录音](docs/app-development.md#连续麦克风)。
- 文件关联、应用消息和可安装输入法见[启动数据与权限](docs/launch.md)。

方向写在 `app.toml` 的 `[app]`：

```toml
orientation = "landscape"
```

不设置时从竖屏启动。退出后桌面回到竖屏。

## 更新契约（SDK 维护者）

以下步骤适用于有配套固件契约的 SDK 维护者，应用工程无需导入契约。

```bash
python tools/import_contract.py /path/to/aster-contract-5.0.0.zip
python -m unittest discover -s tests -v
```

导入后一起检查 `include/`、`contract/`、`hardware/` 和 `targets/` 的变更。日常构建只读仓库里的副本。

发布步骤见 [docs/release.md](docs/release.md)。命令说明见 [docs/sdk-cli.md](docs/sdk-cli.md)。许可见 [NOTICE.md](NOTICE.md)。

源码版在 Linux 构建 RV32 AOT 时需要支持按需内存和看门狗检查的 Aster 版 wamrc，详见[发布指南](docs/release.md)。使用便携包前核对[配套组件](docs/development-kit.md)的 ABI 和契约摘要。

可选的 RGB565 光栅加速和 APP CLI 的能力查询、软件回退和命令格式见[开发手册](docs/app-development.md#图形加速和-app-cli)。[3D 基准测试应用](https://github.com/hello-myj/aster-apps/tree/main/GraphicsBench) 提供从自制模型到绘制与统计的完整示例。
