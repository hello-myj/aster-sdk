# TCP/UDP

当前 ABI 为 5.0.0。应用调用 `aster_network_get_info`、`aster_network_open`、`aster_network_send`、`aster_network_recv`、`aster_network_status`、`aster_network_cancel`、`aster_network_close`。SDK 把它们转到 `aster_net_*`，再通过网络域入口 `env.aster_net_call` 调用服务 11。Wi-Fi 管理使用同一入口的服务 13，见[服务域对照表](services.md#六个服务域)。

`app.toml`：

```toml
abi_min = "5.0"
requires = ["network"]
permissions = ["net"]
```

`wifi` 权限用于扫描和管理无线连接。已有网络时，普通 TCP/UDP 应用只需 `net` 权限。实机先在系统设置中联网。

```bash
aster build apps/network-echo --target xtensa
aster deploy apps/network-echo/dist/xtensa/aster.network.echo.ast --target xtensa --port PORT --run
```

在 SDK 根目录另开终端，运行 `node tools/network_echo_server.cjs`。实机测试前，在示例的 `app.toml` 中把 `NETWORK_HOST` 改成开发机可达的局域网 IPv4 地址，再构建。将 `PORT` 替换为实际串口。无窗口测试保留 `127.0.0.1`，在[模拟器源码](development-kit.md#使用本地模拟器)根目录运行 `node src/cli.js APP.ast --network`，将 `APP.ast` 换成安装包路径。成功日志以 `NETAPP PASS` 结束。

在 FRAME 或 TIMER 里轮询。`ASTER_EAGAIN` 留到下一次事件。Zephyr 参考后端的两个连接槽由 HTTP、MQTT、WebSocket 和 TCP/UDP 共用。HTTPS、MQTTS、WSS 另共用一个 TLS 名额。终态句柄要 `close` 才释放。

单次 IO 最多 2048 字节，UDP 最多 1200 字节。TCP 发送返回的是已入队字节数。UDP 容量不足时返回 `ASTER_EMSGSIZE`，原包保留。TCP 读到 0 表示对端关闭，之后不能再发送。

签名和结构见 [network.h](../include/aster/network.h) 和[底层公共契约](../include/aster/net.h)。其他板由平台后端提供连接和事件，应用应处理暂忙并关闭终态句柄。
