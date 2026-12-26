# 配套组件

当前 ABI 为 5.0.0，见 [SDK 源码契约](../contract/lock.json)。部署前核对设备固件或模拟器实际支持的 ABI，按照[服务迁移指南](services.md)重编应用。

配套二进制由各自仓库发布，版本、下载地址和 SHA256 固定在 `contract/release-family.json`。核对其中的 `abi` 和 `contract_api_sha256`，确保版本与源码契约一致，摘要与本 SDK 的 `contract/api.json` 一致。若组件尚未匹配，可先用独立 SDK 构建和校验安装包。

`aster firmware list` 列出固件。`aster firmware download` 下载。`aster firmware flash` 校验后烧录。`aster sim` 获取桌面模拟器并传递启动参数。下载缓存位于 Windows LocalAppData/Aster/components 或 Linux ~/.cache/Aster/components。

SDK 开发包附带固定版本的组件引用，按需下载配套工具。使用方法见 [开发包使用说明](使用说明.md)。
