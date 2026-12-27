# Windows 应用开发与设备工具

SDK 5.0.3 的 Windows x64 便携包自带 Python 运行环境、WASM 编译器和 RISC-V、Xtensa 两套 AOT 工具。当前 ABI 为 5.0.0。普通应用开发无需 WSL、Visual Studio 或 LLVM。升级时请完整解压到新目录，保留三个 EXE 及配套文件。

## 从开发包开始

在解压目录用 PowerShell 运行以下命令。若已安装，可直接激活目标目录的 `env.ps1`。

```powershell
.\aster.exe --version-json
.\aster.exe install --add-path
. .\env.ps1
aster doctor
aster firmware list
```

`--add-path` 将 SDK 安装目录加入用户 PATH。只想在当前终端使用时可省略该选项，执行安装后仍要运行 `. .\env.ps1`。

## 核对默认命令

在 SDK 目录外新开 PowerShell，检查命令解析顺序和实际版本。

```powershell
Get-Command aster -All
where.exe aster
aster --version-json
```

`Get-Command` 会列出别名、函数和可执行文件，`where.exe` 会列出能找到的命令文件。确认 `sdk_version` 为 `5.0.3`、`abi` 为 `5.0.0`，并将 `build_id` 与新目录中 `.\aster.exe --version-json` 的结果对照。若仍启动旧版，检查同名别名或函数，以及系统和用户 PATH 的目录顺序。也可直接用新目录下的 EXE 完整路径运行。不要混用不同目录的三个工具。

## 创建双架构工程

以下示例在一个尚未创建的目录中生成工程并为两种架构构建。

```powershell
aster init C:\work\my-app --template hello --id com.example.hello --target riscv
aster build C:\work\my-app --aot
aster verify C:\work\my-app\dist\riscv\com.example.hello.ast --target riscv
aster build C:\work\my-app --target xtensa --aot
aster verify C:\work\my-app\dist\xtensa\com.example.hello.ast --target xtensa
```

桌面调试需要[匹配 ABI 5 的模拟器源码](development-kit.md#使用本地模拟器)。设好 `ASTER_SIM_ROOT` 后用 `aster sim --profile osptek-p4 --app C:\work\my-app` 启动。SDK 5.0.3 没有绑定桌面二进制。

## 安装应用和调试

先用 `aster ports` 找到与实体板对应的 USB 标识和实际端口，将 `PORT` 替换为该端口。以下以 P4C5 为例。核对探测结果中的板型、目标架构和 ABI 后，退出运行中的应用、关闭独立串口监视器并执行部署。

```powershell
aster probe --hardware osptek-p4 --port PORT
aster deploy C:\work\my-app\dist\riscv\com.example.hello.ast --hardware osptek-p4 --port PORT --run
```

`serial=shared` 表示传输、安装和启动复用同一连接。双串口设备见[串口传输](serial-console-transfer.md)。控制台操作使用 `--console`，请逐条执行。截图会核对长度和 CRC。调试命令用于串口日志和 shell。

```powershell
aster shell --console PORT aster app list
aster debug --console PORT --seconds 10 --read-only --log C:\work\aster.log
aster screenshot C:\work\screen.png --console PORT
aster diagnose C:\work\aster.log
```

如需升级整机，先读[固件与空卡安装说明](development-kit.md)。`aster firmware download --board lckfb-s3 --output images` 只下载并校验整机镜像。`firmware flash` 从 `0x0` 写入，操作前须核对板型、芯片修订和串口，并保存重要数据。

## 工具分工和历史构建

- `aster.exe` 提供跨平台命令，负责工程、架构与输出路径选择。详见[SDK 命令](sdk-cli.md)。
- `aster-toolchain.exe` 负责底层构建和验包，`aster-device.exe` 负责设备探测、传输和调试。三套工具用 `--version-json` 提供同一发行身份。不要混用不同版本的 EXE。
- 便携发行包由 Linux 主机构建，参见[开发包发布指南](release.md)。历史上的 `tools/package_windows.ps1` 使用 Visual Studio、LLVM、WAMR 和 PyInstaller 在 Windows 构建独立 Xtensa 工具。该流程不用于生成本版双架构便携包。
