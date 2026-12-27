# HTTP Fetch

用 GET 读取一小段 JSON，并在画面上显示结果。需要 `http` 和 `net`。

清单中的应用 ID 为 `aster.http.fetch`，最低 ABI 为 `5.0`，启动所需能力为 `http`。清单申请 `net` 权限。

```text
aster build apps/http-fetch --target xtensa --aot
aster deploy apps/http-fetch/dist/xtensa/aster.http.fetch.ast --target xtensa --port <串口> --run
```

默认请求 `http://127.0.0.1:9080/json`。真机先把 `app.toml` 中 `HTTP_URL` 的主机部分改成设备可访问的地址，再构建。测试服务与模拟器启动命令见[HTTP 说明](../../docs/http.md)。
