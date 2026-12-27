# HTTP Resume

下载到 `/data/file.part`。中断后用 `Range` 和 `If-Range` 续传。服务器返回 200 或校验子不匹配时从头重下。提交前再核对整份临时文件，然后复制到最终文件名。

清单中的应用 ID 为 `aster.http.resume`，最低 ABI 为 `5.0`，启动所需能力为 `http`、`filesystem`、`network`。清单申请 `net`、`fs` 权限。

```text
aster build apps/http-resume --target xtensa --aot
aster deploy apps/http-resume/dist/xtensa/aster.http.resume.ast --target xtensa --port <串口> --run
```

固件源码的 `tools/validation/network_resume_server.cjs` 提供测试服务。在固件目录另开终端运行 `node tools/validation/network_resume_server.cjs`。示例默认访问 `127.0.0.1:9082`。实机测试前，请把 `app.toml` 的 `HTTP_URL` 主机部分换成开发机局域网地址，保留测试路径和参数后再构建。
