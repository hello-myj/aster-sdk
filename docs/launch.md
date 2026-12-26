# 从一个应用打开另一个应用

系统一次运行一个前台应用。文件、短消息和输入法共用启动数据，分别使用系统域中的服务 16 和 18。所有接口见 [launch.h](../include/aster/launch.h)。应用依然只导入实际使用的功能域。

| 用途 | 发起方 | 接收方 | 接收内容 |
| --- | --- | --- | --- |
| 打开文件 | `fs`、`sd` | `fs`、`sd` 及对应的 `file_types` | 共享 SD 的 UTF-8 路径 |
| 发送消息 | `ipc` | `ipc` | 1 到 256 字节，允许包含零 |
| 请求输入 | `ime` | `ime` 及 `input_method = true` | 调用方令牌及最多 255 字节的长度限制 |
| 回复输入 | 当前输入法 | 本次请求的发起应用 | 令牌、限制和 UTF-8 文本。零长度代表取消 |

运行时填入发送方 ID。应用不能替换这个字段，也不会接收对方的文件句柄或权限。接收内容仍由其他应用提供，应检查长度、类型和允许的发送方。涉及覆盖、删除、发送或联网时，先展示给用户确认。

## 调用和返回

先保存自己的编辑状态。成功返回 `ASTER_OK` 代表请求已排队。请结束当前回调。旧实例正常退出并释放资源后，系统才启动目标应用。如果发生异常、撤权或目标包更新，旧请求可能被丢弃。接口不提供持久化消息队列或必达保证。

在 `aster_app_init` 或 `aster_app_start` 调用一次 `aster_launch_read`。结果结构共 336 字节，路径或文本的 `length` 不含末尾的零。读取成功即消费。普通启动或重复读取返回 `ASTER_ENOENT`。设备尚未实现相应服务时返回 `ASTER_ENOTSUP`，也可先用 `aster_svc_query` 查询版本 1.0 和操作掩码。

```c
#include <aster/aster.h>

static int read_request(void)
{
    aster_launch_t request;
    int rc = aster_launch_read(&request, sizeof(request));
    if (rc == ASTER_ENOENT || rc == ASTER_ENOTSUP) return ASTER_OK;
    if (rc < 0) return rc;
    if (request.kind == ASTER_LAUNCH_FILE) {
        aster_handle_t file;
        rc = aster_fs_open(request.path, request.length, ASTER_FS_O_RDONLY, &file);
        if (rc < 0) return rc;
        /* 在这里校验文件头，按需分块读取。 */
        return aster_fs_close(file);
    }
    return ASTER_OK;
}
```

## 文件关联

接收方的 `app.toml` 可声明下列字段。安装后由系统登记，卸载后自动移除。扩展名为 1 到 12 位小写英文字母或数字，不含点号，去重后最多 8 项。重复或格式错误会导致构建和安装失败。

```toml
[app]
id = "example.player"
permissions = ["fs", "sd"]
file_types = ["264", "h264"]
```

发起方传递 `/sd/` 下的共享文件，完整路径上限 159 个 UTF-8 字节。不接受私有目录、反斜杠、控制字符、保留名和含 `..` 的路径。扩展名匹配不区分 ASCII 大小写。关联只决定处理应用。接收方需要重新打开并检查文件，处理文件已消失、已变更或格式不符的情况。

```c
const char path[] = "/sd/video/demo.h264";
int rc = aster_file_open(path, sizeof(path) - 1, NULL, 0);
```

没有匹配时返回 `ASTER_ENOENT`。如果有多个候选，返回 `ASTER_EBUSY`。从序号 0 调用 `aster_file_handler`，直到返回 `ASTER_ENOENT`。展示名称和应用 ID，选择后将 ID 和实际字节长度传给 `aster_file_open`。当前实例已排队时也会返回 `ASTER_EBUSY`。

## 短消息

可直接构建 [send-note](../apps/send-note/src/main.c)，在安装了 `aster.notes` 的设备或模拟器中验证。样例只申请 `ipc`。消息按原始字节复制，接收端若需要字符串，应校验 UTF-8、控制字符和长度，不能假设 `data` 末尾有零。

## 可安装输入法

调用方使用 `aster_ime_list(index, &handler)` 枚举提供方。显示 ID 和名称让用户选择，把输入法 ID、单调递增的非零令牌和待编辑内容保存在自己的 KV 或私有数据中。再调用 `aster_ime_request(id, id_len, token, limit)`。令牌由应用定义，系统仅原样回传。输入法不会收到原来的正文。

提供方声明 `input_method = true` 和 `permissions = ["ime"]`。成功读取 `ASTER_LAUNCH_IME_REQUEST` 后才能调用 `aster_ime_commit(text, bytes)`，一次请求只允许一次回复。字节数不能超过请求限制，文本必须是完整 UTF-8，且不能内嵌零。用 `aster_ime_commit(NULL, 0)` 取消。普通启动时不允许提交输入。

调用方重新启动后先检查 `ASTER_LAUNCH_IME_RESULT`、发送方、令牌及长度，再消费保存的请求标记。取消、没有回复或不匹配时保持原内容。请勿通过不受信任的输入法输入密钥和密码。
