# Aster SDK 5.0.2

本次同步 Windows x64 和 Linux x64 开发包中的手册、开发 Skill、模板和示例。**ABI 保持 5.0.0。** 已用 SDK 5.0.0 或 5.0.1 编译的 ABI 5 应用可以继续使用，无需为本次文档更新重新烧录固件。

## 改动和优化

- [开发 Skill](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.2/.agents/skills/aster-app-development/SKILL.md) 与 [APP 开发手册](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.2/docs/app-development.md) 统一了 CPU 目标、硬件简称、权限声明、模拟器配置、验包和实机验收步骤。补充连续相机、PCM、录音和板型内存限制。
- 16 个示例与 3 个模板的说明已按工程清单修订。桌面调试使用支持 ABI 5 的模拟器源码和 `ASTER_SIM_ROOT`。立创 S3 的模拟器配置名为 `lckfb-s3`。
- 统一[固件与离线 SD 包](https://github.com/hello-myj/aster-firmware/releases/tag/firmware-v5.0.0)、商城 0.3.11、[ABI 5 独立源](https://aster-releases.obs.cn-south-1.myhuaweicloud.com/aster-source-v5.json)和本地服务的配置说明。提供 P4C5、立创 S3 与 FAKE POD S31 的固件下载与校验。
- 在打包前检查示例和模板的最低 ABI、开发 Skill 标明的 SDK 版本及过时的模拟器参数。发行包解压后再次逐文件核对文档，避免仓库已更新而安装包仍带旧内容。

## 升级

对照此页的 `SHA256SUMS.txt` 核对归档，完整解压到新目录。Windows 运行 `.\aster.exe --version`，Linux 使用 Python 3.12 并运行 `./aster --version`。输出应包含 `Aster SDK 5.0.2 ABI 5.0.0`。离线手册位于 `docs/`，Skill 位于 `.agents/skills/aster-app-development/SKILL.md`，复制时请保留隐藏目录。

[5.0.1 的安装包和校验值](https://github.com/hello-myj/aster-sdk/releases/tag/sdk-v5.0.1)原样保留。若从 ABI 4.x 迁移，请按[服务域迁移说明](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.2/docs/services.md)重新编译应用和相关库。

## 验证

216 项 SDK 测试通过。两套发行包各核对了 42 份文档、42 项契约文件和两种 AOT 后端，并分别构建和验包 4 个独立工程。两包开发 Skill 的 SHA256 均为 `c320c8920a4971cc44b06bef14caadf141556c0d82810196201186ed7fd643c1`。

[源码提交](https://github.com/hello-myj/aster-sdk/tree/49dcd2582f1021c15b80be6fcec054e5b601bd1f) · [使用说明](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.2/docs/使用说明.md) · [开发板和模拟器](https://github.com/hello-myj/aster-sdk/blob/sdk-v5.0.2/docs/development-kit.md)
