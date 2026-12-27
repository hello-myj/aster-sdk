# HTTP/HTTPS

当前 ABI 为 5.0.0。应用调用 `aster_http_request`、`aster_http_status`、`aster_http_read`、`aster_http_header`、`aster_http_cancel`、`aster_http_close`。

```toml
abi_min = "5.0"
permissions = ["net"]
requires = ["http"]
```

HTTPS 再加 `"tls"`。写文件再加权限 `"fs"` 和能力 `"filesystem"`。

`request` 返回正句柄只表示任务已接收。在帧事件里查状态并读取。HTTP 404/500 仍是传输完成，用 status 里的状态码判断。`read` 返回 0 表示读完。

- 与 TCP/UDP、MQTT 共用两个连接槽；HTTPS 与 MQTTS、WSS 共用一个 TLS 名额。
- 请求体最多 2048 字节，URL 最多 1024 字节，头部最多 2048 字节 / 32 个字段，响应队列 2048 字节，单次读取 1..2048 字节。
- 超时 1..600000 ms。重定向最多 3 次，拒绝从 HTTPS 降到 HTTP。
- HTTPS 使用固件配置的 CA 集合；当前默认集合包括 ISRG Root X1、USERTrust ECC 和 GlobalSign Root CA - R3。APP 不能更换信任根或跳过校验。[固件证书配置](https://github.com/hello-myj/aster-firmware/blob/main/docs/distribution-config.md)

```bash
aster build apps/http-fetch --target xtensa
aster build apps/http-download --target xtensa
```

示例默认访问 `127.0.0.1`。测试服务在固件仓库：

```bash
node tools/validation/network_http_server.cjs
```

真机把 `app.toml` 的 `HTTP_URL` 改成设备可访问的服务地址后再构建。无窗口测试请在[模拟器源码](development-kit.md#使用本地模拟器)根目录运行以下命令，将 `APP.ast` 替换为已构建的包路径。默认回环地址要求服务与模拟器运行在同一主机。

```bash
node src/cli.js APP.ast --network
```

从 SDK 根目录逐个构建时，包分别位于 `apps/http-fetch/dist/xtensa/aster.http.fetch.ast` 和 `apps/http-download/dist/xtensa/aster.http.download.ast`。另见[断点续传示例](../apps/http-resume/README.md)。
