# Aster SDK 5.0.0

Windows x64 和 Linux x64 独立开发包均支持 RISC-V 与 Xtensa AOT。源码版本为 [e119482](https://github.com/hello-myj/aster-sdk/tree/e119482edbc427378a69b1b2b91c529c899f88a0)。

## 升级说明

- ABI 5 使用系统、图形、存储、音视频、网络和硬件六个服务入口。应用应从源码重新编译，并使用与板型匹配的 ABI 5 固件和商城。旧固件请继续使用对应版本的 SDK 与商城源。
- 包含 PCM 流式播放、文件关联与应用间通信、输入法、相机流及设备诊断接口。实际能力由板型和固件配置决定。
- 串口部署在写入前检查板型、ABI、设备能力和 AOT 目标。支持在设备可用时复用已校验的资源。
- 官方 ABI 5 商城使用独立入口 `https://aster-releases.obs.cn-south-1.myhuaweicloud.com/aster-source-v5.json`。本次 SDK 发行不绑定固件镜像或模拟器安装包。

## 使用

完整解压独立包。Windows 运行 `.\aster.exe --version`，Linux 运行 `./aster --version` 并使用 Python 3.12。校验下载文件时请对照本页附带的 `SHA256SUMS.txt`。安装和开发步骤见包内手册。

已在 Windows 和 Linux 分别解压验证，核对依赖与两套 AOT 后端，并构建独立示例工程。
