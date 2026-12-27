# 发布开发包

当前 ABI 为 5.0.0。发布时将 `contract/lock.json` 的版本、`contract/api.json` 的 SHA256 与 `contract/release-family.json` 的组件信息逐项核对。配套组件尚未就绪时，按下文构建独立 SDK。[组件说明](development-kit.md) · [应用迁移](services.md)

发布配置位于 `contract/release-family.json`。组件使用固定 Release URL、提交和 SHA256；本地开发包不需要固件源码。

SDK 的发行号由 `tools/release_identity.py` 中的 `SDK_VERSION` 定义。发布补丁版时，保留兼容的 ABI 契约，使用对应的 `sdk-vX.Y.Z` 标签、`sdk_version` 和组件清单。先发布需要绑定的镜像，再更新清单。未绑定的模拟器可通过 `ASTER_SIM_ROOT` 加载。

使用 Python 3.12 在 Linux 构建两种主机包。

```bash
bash release.sh --hosts linux-x64,windows-x64
```

编译器配置由 `toolchains/catalog.json` 固定，包含 Xtensa 和 RISC-V RV32 ILP32F 架构配置。Windows 编译器和 Linux RV32 编译器需提前放入配置指定的缓存目录。输出在 `dist/portable/`。

Linux RV32 编译器使用 Ubuntu 22.04 x64 的 GCC 11.4 和 LLVM 15.0.7 静态库构建。安装 `build-essential cmake ninja-build llvm-15-dev zlib1g-dev` 后，将配套固件仓库放在 SDK 旁边，或设置 `ASTER_WAMR_FIRMWARE` 指向该仓库。维护者可以重建并比对编译器摘要。

```bash
ASTER_WAMR_REVISION=72d95e734ecc9baba43b9bfcd4f8c0a81ef7198c bash tools/build_wamrc_riscv_linux.sh
```

脚本使用 `llvm-config-15`，也可通过 `LLVM_CONFIG` 指定完整路径。打包前会比对编译器与目录清单里的 SHA256。源码版 SDK 可设置 `ASTER_WAMRC` 为生成文件的绝对路径，再构建 `riscv` 目标。发布的开发包会按目标自动选择编译器。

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
