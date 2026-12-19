# Aster SDK 4.7.0

本版提供 Windows x64 和 Linux x64 两套开发包，两者都能构建 Xtensa 和 RISC-V AOT。开发包固定配套的[固件 4.7.0](https://github.com/hello-myj/aster-firmware/releases/tag/firmware-v4.7.0)和 [Windows 桌面模拟器 1.2.0](https://github.com/hello-myj/aster-sim/releases/tag/sim-v1.2.0)。

## 从 4.5.0 升级

- **Windows 原生编译**。直接使用包内编译器构建鱼鹰 P4C5 和 FAKE POD NANO PRO 的新版 RV32 AOT，无需 WSL。立创 ESP32-S3 实战派继续使用 Xtensa。
- **按需内存**。四种硬件描述移除了固定的线性内存上限。普通 APP 可省略 `max_memory`，使用支持增长的分配器按需申请并处理失败。预先分配的固定内存池不会自动扩容。新版 RV32 AOT 保留看门狗检查，请先升级配套固件。
- **新增 8 个可选接口**。ABI 4.6 提供连续麦克风采集。ABI 4.7 提供 RGB565 加速能力查询、单批和双批渲染，以及受权限和命令白名单限制的 `aster_cli_exec`。请按实际导入设置 `abi_min`，并为缺少加速能力的设备保留软件绘制路径。
- **串口与截图**。修复 Windows 关闭 ESP32 原生 USB 串口时可能导致设备复位的问题。截图等待时间随传输长度和波特率调整，旧固件明确拒绝命令时会及时提示。

## 安装与验证

Windows 完整解压 ZIP 后运行 `.\aster.exe install`，按提示加载环境。Linux 解压 tar.gz 后运行 `./aster install` 和 `source env.sh`。下面的示例适用于 RISC-V 设备，立创 S3 请将命令和路径中的 `riscv` 改为 `xtensa`。

```sh
aster init my-app --template hello --id com.example.hello --target riscv
aster build my-app --aot
aster verify my-app/dist/riscv/com.example.hello.ast --target riscv
aster firmware list
```

Windows 可用 `aster sim --profile osptek-p4 --app my-app` 启动已编译的应用。通过串口获取实机画面时执行 `aster screenshot screen.png --console PORT`，将 `PORT` 换成实际控制串口。

[APP 开发手册](https://github.com/hello-myj/aster-sdk/blob/sdk-v4.7.0/docs/app-development.md) · [SDK 命令](https://github.com/hello-myj/aster-sdk/blob/sdk-v4.7.0/docs/sdk-cli.md) · [离线 SD 卡准备](https://github.com/hello-myj/aster-firmware/blob/firmware-v4.7.0/docs/offline-sd.zh-CN.md)
