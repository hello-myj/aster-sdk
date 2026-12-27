# HTTP Download

把固定长度的响应写到 `/data/download.bin` 并核对内容。需要 `http`、`filesystem` 和 `net`、`fs`。

清单中的应用 ID 为 `aster.http.download`，最低 ABI 为 `5.0`，启动所需能力为 `http`、`filesystem`。清单申请 `net`、`fs` 权限。

```text
aster build apps/http-download --target xtensa --aot
aster deploy apps/http-download/dist/xtensa/aster.http.download.ast --target xtensa --port <串口> --run
```

默认请求 `http://127.0.0.1:9080/fixed?n=65536`。真机先把 `app.toml` 中 `HTTP_URL` 的主机部分改成设备可访问的地址，再构建。测试服务与模拟器启动命令见[HTTP 说明](../../docs/http.md)。
