---
name: aster-app-development
description: 使用 Aster SDK 开发 ABI 5.0 的 C、WASM 和 AOT 应用。适用于创建工程、迁移旧应用、实现图形交互或设备功能、模拟调试、构建、验包和真机部署，也适用于用户要求只读开发手册的场景。
---

# Aster 应用开发

首先完整阅读 [APP 开发手册](../../../docs/app-development.md)。手册和它链接的接口指南可独立用于应用开发。用户要求只读手册时，按指定范围取材，正常编辑项目、执行命令和查看诊断结果。无需扫描 SDK 或固件实现。接口未在可用资料中定义时，报告缺口，不猜函数、不改固定契约。

## 核对版本和目标

- 用 `aster --version-json` 分别读取 `sdk_version` 与 `abi`。本版为 SDK 5.0.3。当前 ABI 为 5.0.0，清单写 `abi = "5.0.0"`、`abi_min = "5.0"`。SDK 5.0.0 至 5.0.2 编译的 ABI 5 应用仍可用。ABI 4.x 的应用和含旧导入的静态库按[迁移指南](../../../docs/services.md)从源码重编。
- 保留已有工程的 ID、业务代码和 `[sdk].target`。立创 ESP32-S3 实战派用 `xtensa`，P4C5 和 FAKE POD S31 用 `riscv`。相同 CPU 和 AOT 配置下仍要检查实际能力。`aster_display_get_info` 提供布局尺寸，`aster_system_has_feature` 返回正值才表示可用。
- 必需能力写入 `requires`，可降级能力写入 `optional`，访问权限单独写入 `permissions`。通用应用省略 `supported_boards`。专用应用按设备上报的 `board` 原值限制板型，例如 `aster.esp32s3.lckfb`。商城还可收窄分发范围。
- 编译可用 `--hardware osptek-p4` 选择板型配置，包单独写入 `dist/riscv/osptek-p4/`。普通构建用 `--target`。只有固件命令按 `--board` 选择镜像。应用开发一般无需刷机。`aster firmware list` 列出固件 5.0.1 的三种镜像。新卡可用匹配架构的离线 SD 资源，或通过[独立的 ABI 5 商城入口](https://aster-releases.obs.cn-south-1.myhuaweicloud.com/aster-source-v5.json)初始化。首发商城为 0.3.11。
- S31 的 5.0.1 正式镜像开启 USB 读卡器。自行编译时，源码默认关闭此功能，需要时请启用[读卡器配置](../../../docs/development-kit.md#s31-的-usb-接口)。
- Windows 有多套 SDK 时，用 `Get-Command aster -All` 和 `where.exe aster` 核对命令路径，再用 `aster --version-json` 确认实际版本。

## 创建和实现

先确认 SDK 目录和工程位置。示例从工程父目录运行。已有工程跳过 `init`。

```text
aster doctor
aster init my-app --template hello --id com.example.hello --target xtensa
aster build my-app --aot
aster verify my-app/dist/xtensa/com.example.hello.ast --target xtensa
```

按手册第 3、4 节编写 `app.toml` 和 C 源码。图标用 `icon` 指向 ASTI 文件，`description` 为单行 UTF-8，最多 127 字节。应用调用 SDK 的类型化 C API，由 SDK 路由至系统、存储、硬件、图形、媒体和网络六个 WASM 入口。按需导入，保持回调有界，在暂停、撤权、退出和异常路径处理资源。API 选型如下。

- **绘图与交互**　按实际分辨率布局，静止时避免重复提交。保留式列表和按钮可用 `scene-list` 模板。按第 13 节检查帧事务、裁剪和字体 epoch，初始化失败时降级。应用持有对象池、按钮表和命令区，触摸交给 widgets。暂停和恢复时取消捕获，恢复后使 Scene 失效。Scene 不保证面板局部传输。
- **字体和图像**　按第 14 节使用原生字号和整数基线，透明文字重绘前恢复背景。按显示尺寸选择采样，区分黑色色键和独立 alpha。仅离线素材处理可能需要 Pillow。`graphics-accel` 可选，先查后端上限与单块、双条带、索引扫描线能力，保留软件绘制路径。
- **联网**　手册第 15 至 19 节分别说明 TCP/UDP、HTTP、MP3 输入、MQTT 和 WebSocket。通信需 `net`，配置 Wi-Fi 另需 `wifi`。按协议声明必需能力，TLS 连接还要 `tls`。参考实现共用两个连接槽和一个 TLS 名额。遇到 `ASTER_EAGAIN` 等下次事件，终态仍需关闭句柄。真实网络与确定性回放分开测试。
- **音频**　低延迟采样使用[实时 PCM](../../../docs/services.md)，需 `audio-out` 和 `pcm` 权限。MP3 边下边播另需 `audio-stream`，在实机检查。部分写入保留尾部，成功写完后再 `finish`。循环音效用 [play_ex、set_params 和 effect_stop](../../../docs/continuous-audio.md)，避免逐帧重启。系统 `media-player` 会话可跨应用，退出时不要擅自停止。查询 `ASTER_PLAYER_CAP_SYSTEM_OUTPUT` 后才用 `ASTER_PLAYER_OUTPUT_SYSTEM`。蓝牙发送另查 `ASTER_PLAYER_CAP_BT_SOURCE`，按地址选择设备，收发互斥，SBC 有损。
- **采集与系统服务**　连续麦克风需 `audio-in` 和 `mic` 权限，按打开时的实际格式读取，停止后排空并关闭。相机读取需 `camera` 权限，预览查询服务 17。访问共享 SD 文件需 `fs` 和 `sd`。文件关联、消息和输入法按[启动数据协议](../../../docs/launch.md)处理。应用 CLI 仅用手册列出的命令，声明 `cli`，重连网络另需 `wifi`。

## 验证和交付

1. 先构建并核对包内 ABI、AOT 架构、`supported_boards` 和 `requires`。模拟器执行 WASM，设备运行 AOT。`--no-aot` 仅用于模拟或主机测试。
2. 桌面调试需按[配套组件](../../../docs/development-kit.md)准备 ABI 5 模拟器源码、依赖和桌面核心，设置 `ASTER_SIM_ROOT`，执行 `aster sim --help`。当前没有配套桌面二进制。用 `aster sim --profile lckfb-s3 --app my-app` 或 `--profile osptek-p4` 调试。独立资源目录可用 `--resources`。
3. 用户要求真机部署时，先退出应用、返回桌面并关闭串口监视器。用 `aster ports` 查看连接标识，用 `aster probe --hardware lckfb-s3 --port PORT` 核对当前板型和 ABI，再运行 `aster deploy my-app/dist/xtensa/com.example.hello.ast --hardware lckfb-s3 --port PORT --run`。将 `PORT` 替换为实测端口。`serial=shared` 时只给 `--port`，双串口参见[串口传输](../../../docs/serial-console-transfer.md)。应用素材应通过 `assets` 打入一个 AST，商城可额外安装资源树。P4C5 上可选[已校验资源复用](../../../docs/sdk-cli.md#可选的串行资源复用)。
4. [串口续传](../../../docs/serial-console-transfer.md#传输与续传)由 SDK 5.0.3 核对偏移并恢复传输。S31 的 USB 串口 `ACK` 丢失问题由固件 5.0.1 修复。等待设备同步时不要重复发包。若缺少最终 `OK` 或安装回执，先查设备状态和已安装版本。
5. 按需用[触摸回放](../../../docs/touch-replay.md)和[离线诊断](../../../docs/diagnose.md)复核应用行为。交付工程位置、构建命令、包路径、验证结果与未覆盖项。区分离线校验、模拟器测试和实机运行。

如需单独部署此 Skill，请一并复制 `docs/` 和对应参考文件，保持相对路径或逐一更新文档链接。
