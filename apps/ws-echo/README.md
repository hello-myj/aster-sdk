# WebSocket Echo

连接 `ws://` 或 `wss://`，发送并收回一条消息。需要 `websocket` 和 `net`。WSS 再声明 `tls`。

清单中的应用 ID 为 `aster.ws.echo`，最低 ABI 为 `5.0`，启动所需能力为 `websocket`、`network`。清单申请 `net` 权限。

```text
aster build apps/ws-echo --target xtensa --aot
aster deploy apps/ws-echo/dist/xtensa/aster.ws.echo.ast --target xtensa --port <串口> --run
```

真机先在系统设置里联网。将 `app.toml` 的 `WS_HOST` 和 `WS_PORT` 改成可访问的主机和端口后重新构建。使用 WSS 时把 `WS_TLS` 设为 `1`，在 `requires` 中加入 `tls`，并确认系统时间和证书可信。
