# 统一 SDK 命令（Windows / Linux）

SDK 提供 `aster` 命令。项目只需要 `app.toml`、源代码和素材。当前 ABI 为 5.0.0。SDK 5.0.3 可以直接使用 SDK 5.0.0 至 5.0.2 编译的 ABI 5 包。从 ABI 4.x 迁移时，按[迁移步骤](services.md)更新工程并重新构建。

## 版本、固件和本地模拟器

- `aster --version` 同时显示 SDK 版本与 ABI。自动化可读取 `aster --version-json` 中的 `sdk_version`、`abi`、`commit` 和 `build_id`。混用不同发行版的工具可能导致构建或部署失败。
- `aster firmware list` 列出固件 5.0.1 的三种整机镜像。`aster firmware download --board lckfb-s3 --output images` 只下载并校验立创 S3 完整镜像。刷机、空卡准备及离线资源见[配套组件](development-kit.md)。应用开发通常无需刷机。
- 桌面模拟器通过 `ASTER_SIM_ROOT` 使用本地 ABI 5 源码。按[本地模拟器](development-kit.md#使用本地模拟器)准备依赖和桌面核心后运行 `aster sim --help`。SDK 5.0.3 不绑定桌面二进制。

## Linux 安装与环境

当前便携包支持 x86_64 Linux、Python 3.12，包含 Python 依赖及 wasi-sdk / AOT 编译器。完整解压后运行 `./aster install`，再 `source env.sh`。以下 `./bin/aster` / venv 安装步骤针对 SDK 源码仓库（Python 3.11+）。Python 版本太旧时，先通过发行版包管理器安装 Python 3.11+ 和对应 venv 包（例如 Ubuntu 24.04 的 `python3 python3-venv`）。

```bash
cd /path/to/aster-sdk
./bin/aster install --add-path
source ./env.sh
aster doctor
```

`install` 把 pyserial 和 cryptography 安装到 SDK 的 `.venv-linux`，不修改系统 Python。`--flash` 额外安装 esptool，用于刷固件。首次安装需要联网访问 Python 包仓库。若 Windows Git 检出把 Linux 工具链符号链接变成小文本文件，安装时会恢复这些链接。

`--add-path` 在当前用户的 `~/.bashrc` 或 `~/.zshrc` 中写入一个可重复更新的 Aster 区块；可用 `--profile /path/to/profile` 指定其他文件。`source env.sh` 立即在当前终端生效；以后交互终端自动生效。登录 shell、CI 可直接 source 该文件。

## Windows 安装与环境

完整解压到固定目录，保留三个 EXE 和 `runtime/`、`tools/`、`toolchain/` 等所有子目录。便携包包含 Python 依赖、Wasm 编译器和各目标的 AOT 编译器，不需要安装 Python、WSL 或 Visual Studio。

```powershell
cd <SDK目录>
.\aster.exe install --add-path
. .\env.ps1
aster doctor
```

`--add-path` 更新当前用户 PATH，新开的终端生效。PowerShell 当前终端使用 `. .\env.ps1`，CMD 使用 `call env.cmd`。若安装了多套 SDK，请按 [Windows 版本检查](windows-tools.md#核对默认命令)确认实际执行的是哪一套。

开发 SDK 源码时，也可使用 `bin\aster.cmd`（优先调用 `dist\windows\aster.exe`，没有 EXE 时调用 Python 3.11+）；源码依赖环境使用 `.venv-windows`，与 Linux 的 venv 分开。源码方式需要本机 Windows wasi-sdk 和 AOT 编译器，便携 SDK 已包含这些工具。[便携 SDK 打包说明](release.md)

## 创建、编译、运行

安装并激活后，两个平台的项目命令完全相同：

```text
aster templates
aster init my-game --template swipe-game --id com.example.mygame --name "My Game" --target xtensa
cd my-game
aster build
aster verify dist/xtensa/com.example.mygame.ast --target xtensa
```

- `templates`：列出内置模板。包括 `hello`、`swipe-game` 和滚动设置页 `scene-list`。
- `init <目录>`：创建项目，拒绝覆盖已有目录。目录可以在 SDK 之外。
- `--template`：选择模板，默认 `hello`。
- `--id`：应用唯一标识，建议使用 `com.example.game`；省略时从目录名生成 `app.<目录名>`。更改名称不必更改 ID。
- `--name`：安装到设备后显示的应用名称，省略时使用目录名。
- `--target` 选择 CPU 平台。当前支持 `xtensa`（ESP32-S3）和 `riscv`（ESP32-P4、ESP32-S31）。新板可以沿用已有架构。以 `aster targets` 输出为准。
- `--hardware` 选择已知板型。构建时据此选择架构和输出目录，`run`、`deploy`、`probe` 和 `push` 还会核对设备上报的板型 ID。若同时指定 `--target`，两者必须匹配。仅构建时不会给通用包添加板型限制。
- `build [项目目录]`：编译并验证 `.ast` 包，省略目录时使用当前目录。真实设备必须包含 AOT；`--aot` 强制开启，`--no-aot` 仅用于模拟器/主机测试。设备安装和启动均不回退 WASM。
- `run [项目目录]`：编译、传输、安装并启动应用。`--no-build` 使用已有包。
- `--port`：文件传输端口，填系统枚举到的串口，例如 `aster run --port <串口>`。探测返回 `serial=shared` 时，安装和运行使用同一个端口。上传前关闭占用该口的监视器。

Linux 串口需要当前用户具有读写权限；通常由设备所属的 dialout/uucp 组控制，按发行版配置后重新登录。`install` 不自动修改用户组或使用 sudo。

未指定板型时，项目构建优先使用命令行 `--target`，其次是项目 `[sdk].target`、`ASTER_TARGET` 和 SDK 默认平台。按架构构建时，输出在项目的 `build/<target>/` 和 `dist/<target>/<id>.ast`。显式使用 `--hardware` 时，输出在架构目录下按简称再分一层。新增素材或多个 C 文件在 `app.toml` 的 `assets` / `sources` 中声明。

## 可选的串行资源复用

鱼鹰 P4C5 使用支持资源复用的固件时，`deploy` 和 `run` 可加 `--reuse-assets`。先回到设备桌面，使用**完整、已验包的 AST**。开发者无需生成第二种发布包。

```text
aster deploy dist/riscv/osptek-p4/com.example.mygame.ast --hardware osptek-p4 --reuse-assets --run
aster run ./my-app --hardware osptek-p4 --reuse-assets
```

- 默认关闭。旧固件、无内嵌资源、非标准资源布局及预计无法节省字节的包沿用完整传输。复用仅适用于 AST 内的 `assets`，不读取共享 SD 文件、应用数据、存档或商城额外资源目录。
- SDK 在同一连接上核对板型、ABI 和必需能力。支持的固件额外通告 `reuse=1`。对于适合复用的包，SDK 先通过 `aster app info <id>` 查询已安装的版本槽。首次安装或没有版本槽时直接发送一次完整包。设备状态不明、ID 不符或应用正运行时停止。
- 已有同 ID 版本槽时，首次只传程序、原资源表、校验信息和原签名。设备逐文件核对路径、长度和 SHA-256。缺项较少时最多再传一次含缺项的传输包，程序和校验信息也随第二次发送。若有槽但实际资源全部变化，首次查询后仍可能额外传输程序部分。
- 设备使用原安装包大小的内存重建原始字节，核对整包 SHA-256 后仍执行现有的 ABI、权限、签名策略和版本槽提交。节省的是传输字节。安装所需的内存和 SD 空间仍应按完整包预留。
- 明确的缓存未命中或未进入安装的传输拒绝可以回退原完整包。设备身份变化、安装拒绝、超时或确认丢失会停止，不自动重复安装。先用设备应用列表确认状态再决定是否重试。原安装包不会被改写。

## 其他命令

```text
aster targets
aster doctor
aster verify dist/xtensa/com.example.mygame.ast
aster deploy dist/xtensa/com.example.mygame.ast --target xtensa --port <串口> --run
aster run ./my-app --hardware osptek-p4 --port <串口>
aster deploy dist/riscv/osptek-p4/com.example.mygame.ast --hardware osptek-p4 --run
aster ports
aster probe --hardware lckfb-s3 --port <串口>
aster debug --console <串口>
aster screenshot screen.png --console <串口>
aster shell --console <串口> aster sys info
```

`doctor` 检查依赖与工具链位置。`verify` 从包中读取目标架构，并显示板型及必需能力。`deploy` 传输和安装现成包，加 `--run` 可在安装后启动。`debug` 查看串口日志。设备子命令的其他参数通过 `aster <命令> --help` 查询。

部署前会检查包内 AOT、设备板型、ABI、存储和当前必需能力。自动探测会跳过不匹配的设备，无法唯一选定时请显式指定 `--port`。详见[串口传输](serial-console-transfer.md)。

`screenshot` 从支持截图的固件读取当前画面并保存为 PNG。在桌面可用 `--page home` 或 `--page apps` 指定首页或分类选择页。新版 FLUX 桌面也支持 `all`、`media`、`games` 和 `explore`，可直接检查各分类的画面。页面请求会切换当前显示，不会启动应用。SDK 根据固件声明的传输长度和串口波特率调整等待时间，核对数据分块和 CRC 后再写入文件。例如 480×480 的未压缩截图在 115200 波特率下可能需要近一分钟。固件明确拒绝截图时，命令会立即报错。

`aster env --shell bash` / `powershell` / `cmd` 输出激活当前 SDK 的命令，`aster source` 是别名。例如 Linux `eval "$(aster env --shell bash)"`，PowerShell `aster env --shell powershell | Out-String | Invoke-Expression`。子进程不能直接修改父终端环境，因此要 source/执行输出的环境脚本。

`aster new` 是 `init` 的别名。`aster build --all --target xtensa` 将 SDK 示例统一写入 SDK 根目录下的 `dist/xtensa/`。单独运行 `aster build apps/chess --target xtensa` 时，包在 `apps/chess/dist/xtensa/`。底层 `tools/build.py` 的默认工作目录为 SDK 根目录，可用 `ASTER_WORKSPACE` 指定输出根目录。`aster build --clean` 删除当前项目的整个 build/dist 目录（项目构建产物）；不要在这些目录保存源码。

`aster deploy --help` 列出串口安装参数。该命令传输一个 AST，安装时处理包内素材；`--resources` 属于桌面模拟器。独立游戏资源可借助应用商城安装器部署。完整示例见[从工程到设备](https://github.com/hello-myj/aster-firmware/blob/main/docs/quickstart.md)。模拟器执行 WASM，设备运行匹配 CPU 的 AOT。
