# MQTT Echo

连接 MQTT 3.1.1，订阅并发布一条消息。需要 `mqtt` 和 `net`。MQTTS 再声明 `tls`。

清单中的应用 ID 为 `aster.mqtt.echo`，最低 ABI 为 `5.0`，启动所需能力为 `mqtt`、`network`。清单申请 `net` 权限。

```text
aster build apps/mqtt-echo --target xtensa --aot
aster deploy apps/mqtt-echo/dist/xtensa/aster.mqtt.echo.ast --target xtensa --port <串口> --run
```

真机先在系统设置里联网。将 `app.toml` 的 `MQTT_HOST` 和 `MQTT_PORT` 改为消息服务器的主机和端口后重新构建。使用 MQTTS 时把 `MQTT_TLS` 设为 `1`，在 `requires` 中加入 `tls`，并确认系统时间和证书可信。
