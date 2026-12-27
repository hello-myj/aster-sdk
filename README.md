# Aster SDK

[SDK 5.0.1 下载](https://github.com/hello-myj/aster-sdk/releases/tag/sdk-v5.0.1) · [更新说明](release/NOTES.md) · [开发板固件和模拟器](docs/development-kit.md)

当前 ABI 为 5.0.0，CPU 目标为 `xtensa`（ESP32-S3）和 `riscv`（ESP32-P4、ESP32-S31）。应用包含 `<aster/aster.h>`，调用 `aster_*` C 接口。SDK 按系统、存储、硬件、图形、媒体和网络六个服务域选择 WASM 入口。应用只需导入实际用到的域。

**从 ABI 4.x 迁移时需要重新编译。** SDK 5.0.0 编译的 ABI 5 应用可以继续使用。 将 `app.toml` 的 `[app]` 更新为 `abi = "5.0.0"`、`abi_min = "5.0"`，清理旧产物并重新生成 WASM、AOT 和安装包。只改版本字段无法更新导入表。运行前确认固件或模拟器支持同一份 ABI 5.0 契约。见[迁移步骤、服务域路由与实时 PCM](docs/services.md)。

从[开发包使用说明](docs/使用说明.md)选择源码或便携包，再从 [APP 开发手册](docs/app-development.md)查询接口、权限和最低 ABI。每个示例 README 列出其清单声明的启动条件。

首次开机的字体和商城资源可由 SDK 本地服务提供，参见 [初始化资源服务器](docs/setup-server.md)。
免服务器发布见 [GitHub 静态分发](docs/github-distribution.md)，包含自动编译、发布及设备源配置。

## 设备回归

[离线诊断](docs/diagnose.md)可从串口记录和回放结果中提取带行号的 JSON 报告，便于定位复位、回调超时、异常退出和内存变化。

[串口触摸与 JSON 回放](docs/touch-replay.md)需要启用触摸注入的开发固件。设备与应用身份检查通过后，命令会逐步记录实际触点、耗时和检查点。另有[七个 P4C5 服务探针](experimental/services/README.md)，涵盖低内存、权限、流式音频、异常终止和重开。

## 选择 APP 架构

立创 ESP32-S3 实战派使用 `xtensa`，鱼鹰光电 P4C5 和 FAKE POD NANO PRO 使用 `riscv`。同一工程按需为每个架构构建 AOT 包。日常执行 `aster build` 即可使用项目的 `[sdk].target`。相同架构和 AOT 配置的新板可以直接使用架构包。设备每次启动 APP 时检查所需能力，已有脚本可继续用 `--hardware` 作为已知板型的架构简称。专用 APP 可在 `[app].supported_boards` 列出允许启动的板型 ID，用 `aster verify 文件.ast` 查看。命令及产物路径见[开发包使用说明](docs/使用说明.md)。

## 安装

Linux 源码仓库：

```bash
./bin/aster install --add-path
source ./env.sh
```

Windows 便携包：

```powershell
.\aster.exe install --add-path
. .\env.ps1
```

## 创建和运行

```text
aster doctor
aster init my-game --template swipe-game --id com.example.mygame --target xtensa
cd my-game
aster build
aster run --port <串口>
```

`hello` 是最小示例，`swipe-game` 带滑动和音效，`scene-list` 是滚动设置页。输出在项目的 `build/xtensa/` 和 `dist/xtensa/`。设备只运行 AOT。`--no-aot` 只用于模拟器和主机测试。

```bash
aster verify dist/xtensa/<应用>.ast
aster deploy dist/xtensa/<应用>.ast --target xtensa --port <串口> --run
```

握手返回 `serial=shared` 时，日志、安装和启动使用同一个串口。上传前关闭占用该口的监视器。

批量编译示例：

```bash
python tools/aster.py build --all --target xtensa --aot
```

## 能力

在 `app.toml` 声明 `requires` 和 `permissions`。运行时用 `aster_system_has_feature()` 和 `aster_display_get_info()` 查询能力和屏幕尺寸。

- Wi-Fi：`requires = ["wifi"]`，`permissions = ["wifi"]`，见 [docs/wifi.md](docs/wifi.md)。
- TCP/UDP：见 [docs/network.md](docs/network.md)。
- HTTP：见 [docs/http.md](docs/http.md)。
- 时间：见 [docs/time.md](docs/time.md)。
- 实时 PCM 输出需要 `audio-out` 能力和 `pcm` 权限。鱼鹰 P4C5 的配置、写入与排空示例见[服务调用指南](docs/services.md)。

方向写在 `app.toml` 的 `[app]`：

```toml
orientation = "landscape"
```

不设置时从竖屏启动。退出后桌面回到竖屏。

## 更新契约

```bash
python tools/import_contract.py /path/to/aster-contract-5.0.0.zip
python -m unittest discover -s tests -v
```

导入后一起提交 `include/`、`contract/` 和 `targets/`。日常构建只读仓库里的副本。

发布步骤见 [docs/release.md](docs/release.md)。命令说明见 [docs/sdk-cli.md](docs/sdk-cli.md)。许可见 [NOTICE.md](NOTICE.md)。

源码版在 Linux 构建 RV32 AOT 时需要支持按需内存和看门狗检查的 Aster 版 wamrc，详见[发布指南](docs/release.md)。使用便携包前核对[配套组件](docs/development-kit.md)的 ABI 和契约摘要。

可选的 RGB565 光栅加速和 APP CLI 的能力查询、软件回退和命令格式见[开发手册](docs/app-development.md#图形加速和-app-cli)。[3D 基准测试应用](https://github.com/hello-myj/aster-apps/tree/main/GraphicsBench) 提供从自制模型到绘制与统计的完整示例。
