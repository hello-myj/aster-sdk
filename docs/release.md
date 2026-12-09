# 发布开发包

`contract/lock.json` 标识源码公开 ABI，`contract/release-family.json` 固定开发包与配套组件。4.5.0 系列配套固件 4.5.0 和 Windows 模拟器 1.1.0。[组件说明](development-kit.md)

发布配置位于 `contract/release-family.json`。组件使用固定 Release URL、提交和 SHA256；本地开发包不需要固件源码。

先发布配套固件镜像和桌面模拟器，再更新组件引用。使用 Python 3.12 在 Linux 构建两种主机包：

```bash
bash release.sh --hosts linux-x64,windows-x64
```

编译器配置由 `toolchains/catalog.json` 固定，包含 Xtensa 和 RISC-V RV32 ILP32F 架构配置。Windows 编译器依赖需提前放入配置所指定的缓存目录。输出在 `dist/portable/`。

发布维护者可在 Linux 构建 Windows RV32 编译器。运行 `bash tools/build_wamrc_riscv_windows.sh`，以配套固件的 WAMR 源码和固定版本 LLVM 生成 `wamrc.exe`。脚本使用 MinGW-w64 和 LLVM 的宿主工具。Windows 应用开发者直接使用 SDK 自带的编译器。

若当前 ABI 的配套固件和模拟器 Release 还未发布，可先生成独立 APP SDK。带有 `standalone` 字样的压缩包包含编译、校验和部署工具。`aster firmware` 和 `aster sim` 的组件下载命令需要配套发行包。

```bash
bash release.sh --hosts windows-x64 --sdk-only
```

Linux 包会使用包内工具创建独立工程，逐一编译并校验各 CPU 的 AOT。Windows 包解压后验证：

```powershell
.\runtime\python.exe .\tools\verify_windows_release.py .
```

Windows 验证会清除外部编译器和 WSL 覆盖配置，直接用包内 EXE 构建各架构。RV32 安装包会额外检查 AOT 格式 v6 和私有线性内存的看门狗标志。

发布附件清单包含文件大小、SHA256 与固定下载 URL。发布任务先校验文件，再创建 Release。已有同名 Release 不会覆盖。
