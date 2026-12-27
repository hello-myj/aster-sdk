# TCP/UDP Echo

在帧事件里收发 TCP 和 UDP，并核对回包。需要 `network` 能力和 `net` 权限。

清单中的应用 ID 为 `aster.network.echo`，最低 ABI 为 `5.0`，启动所需能力为 `network`。清单申请 `net` 权限。

```text
aster build apps/network-echo --target xtensa --aot
aster deploy apps/network-echo/dist/xtensa/aster.network.echo.ast --target xtensa --port <串口> --run
```

在 SDK 根目录另开终端，运行 `node tools/network_echo_server.cjs`。实机测试前，把 `app.toml` 的 `NETWORK_HOST` 改成开发机局域网 IPv4 地址后重新构建。无窗口模拟器测试保留 `127.0.0.1`，见[网络测试步骤](../../docs/network.md)。成功日志以 `NETAPP PASS` 结束。
