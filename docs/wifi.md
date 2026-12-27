# Wi-Fi 扫描与连接

ABI 5 的网络域入口为 `env.aster_net_call`，Wi-Fi 管理使用服务 13。需要扫描、连接或管理配置的应用在 `app.toml` 的 `[app]` 中声明以下字段。

```toml
requires = ["wifi"]
permissions = ["wifi"]
```

只通过现有连接访问服务器的应用按协议声明能力和 `net` 权限，无需接管 Wi-Fi。参见 [TCP/UDP](network.md) 和 [HTTP/HTTPS](http.md)。

## 异步扫描

点击扫描时只提交一次。先检查立即返回的错误，提交成功后再在后续帧或定时器事件中轮询。`ASTER_EBUSY` 表示设备正在处理操作。遇到 `ASTER_ENOMEM` 应提示内存不足并允许稍后重试，避免把提交失败显示成空列表。

```c
#include <aster/aster.h>

static aster_wifi_ap_info_t aps[ASTER_WIFI_AP_MAX];

static int start_scan(void)
{
    if (aster_system_has_feature(ASTER_FEATURE_WIFI) <= 0)
        return ASTER_ENOTSUP;
    return aster_wifi_scan_start();
}

/* Call on later events only after start_scan() returned ASTER_OK. */
static int poll_scan(void)
{
    aster_wifi_info_t wifi = { .size = sizeof(wifi), .version = 1 };
    int rc = aster_wifi_status(&wifi, sizeof(wifi));
    if (rc < 0) return rc;
    if (wifi.operation != ASTER_WIFI_OP_NONE) return ASTER_EAGAIN;
    if (wifi.last_operation != ASTER_WIFI_OP_SCAN) return ASTER_ENOENT;
    if (wifi.last_result < 0) return wifi.last_result;
    return aster_wifi_scan_results(aps, ASTER_WIFI_AP_MAX);
}
```

`poll_scan()` 返回非负值时才用它更新列表，0 表示本次未发现热点。结果按信号强度排序，最多 `ASTER_WIFI_AP_MAX` 项。`ASTER_EAGAIN` 留到后续事件处理，其他负值结束本次轮询并报告失败。首个扫描完成前直接取结果可能返回 `ASTER_ENOENT`。

## 连接与重连

- 优先在设备系统设置内输入凭据。应用需要管理连接时，调用 `aster_wifi_connect(ssid, ssid_len, password, password_len)`，长度按字节计，不含结尾的零。开放网络的密码长度填 0。优先使用 2.4 GHz 个人网络，具体频段和认证方式由板级后端决定。不要把密码写入源码、日志或报告。
- `aster_wifi_disconnect`、`aster_wifi_reconnect` 和 `aster_wifi_forget` 也采用异步提交。操作终止后核对 `last_operation` 与 `last_result`。`ASTER_WIFI_STATE_COMPLETED` 和有效的 `ipv4` 可帮助判断本地连接是否完成，能否访问商城还要验证 DNS、时间和实际 HTTPS 请求。
- 设备保存最近一次成功连接的配置，存储可用后可重连。`aster_wifi_get_saved_ssid` 返回已保存的网络名，缺少配置时返回 `ASTER_ENOENT`。保护含系统配置的存储卡。应用退出或权限被撤销时停止轮询。

完整字段见 [wifi.h](../include/aster/wifi.h)。鱼鹰 P4C5 通过外接 C5 提供网络，应用使用相同的接口。
