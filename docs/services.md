# ABI 5.0 服务域与实时 PCM 输出

当前 ABI 为 5.0.0。应用包含 `<aster/aster.h>`，使用 `aster_display_get_info`、`aster_http_read` 等具名 C 接口。SDK 根据服务 ID 选择对应域的 WASM 入口并打包参数。生命周期函数仍由应用导出。

## 迁移已有工程

SDK 5.0.2 继续使用 ABI 5.0.0。由 SDK 5.0.0 或 5.0.1 编译的 ABI 5 安装包可继续使用。以下步骤适用于从 ABI 4.x 迁移的工程。

1. 使用同一份 SDK 的头文件、辅助库和构建工具。删除工程自行声明的旧 `ASTER_I("aster_…")` 导入，改用公开 C 接口。若工程链接了包含旧导入的对象文件或静态库，也要从源码重新编译。
2. 在 `app.toml` 的 `[app]` 中设置 `abi = "5.0.0"` 和 `abi_min = "5.0"`，保留原有的权限和能力声明。也可以省略这两个版本字段，由 SDK 根据契约填写。
3. 确认工程的 `build/` 和 `dist/` 中只有生成物。在工程目录运行下列命令。第一条命令会删除这两个目录并退出。按目标架构重新生成 WASM、AOT 和安装包。

```text
aster build --clean
aster build --target riscv
aster verify dist/riscv/<应用ID>.ast
```

ESP32-S3 工程将命令和路径中的 `riscv` 替换为 `xtensa`。设备固件或模拟器也须支持同一份 ABI 5.0 契约。只改版本号或重新封装无法更新程序的导入表。配套组件的核对方法见[开发包说明](development-kit.md)。

## 权限与设备能力

`contract/api.json` 的 `permissions` 定义了十二种权限和对应位掩码。清单不能出现重复名称。读取麦克风需要 `mic`，读取相机帧需要 `camera`，实时 PCM 输出需要 `pcm`，发送或接收应用消息需要 `ipc`，使用或提供输入法需要 `ime`。系统在执行操作时检查授权。P4C5 允许可信串口在运行中撤权。收到 `ASTER_EPERM` 时停止提交，恢复授权后重新打开资源。

`aster_ws_connect_with_headers` 仅用于 WSS。可附带 Authorization、Device-Id、Client-Id、Protocol-Version 各一行。每行以 CRLF 结束，合计不超过 768 字节，无末尾空行。握手仍检查证书和设备时钟。凭据不能写入 URL、截图或调试日志。

## 六个服务域

每个域有一个入口，模块只需导入实际用到的域。六个入口均使用 `(iiiiii)i` 签名，接收六个 32 位参数 `route, a, b, c, d, e`，返回一个 32 位值。libc 内置函数的导入规则保持不变。

| 服务域 | WASM 导入 | 服务 ID 与用途 |
| --- | --- | --- |
| 系统 | `env.aster_sys_call` | 1 核心服务，3 系统信息、帧率和 CLI，4 应用管理，6 日期和时间，12 定时器，16 [文件关联与消息](launch.md)，18 [输入法](launch.md) |
| 存储 | `env.aster_storage_call` | 8 文件系统和 KV |
| 硬件 | `env.aster_hw_call` | 7 相机、传感器和按键，15 触摸输入，17 [相机连续采集](../include/aster/camera.h) |
| 图形 | `env.aster_gfx_call` | 9 显示器计数、显示信息、表面和绘制，10 图片，14 光栅加速 |
| 媒体 | `env.aster_media_call` | 2 实时 PCM，5 录音、音效、压缩流和系统播放器 |
| 网络 | `env.aster_net_call` | 11 网络通信，13 Wi-Fi |

`route` 的高 16 位是服务 ID，接下来 8 位是服务主版本，低 8 位是操作号。把路由发给错误的域会返回 `ASTER_ENOTSUP`。例如查询 PCM 能力时，`aster_svc_query` 调用系统域的核心服务，查询目标 ID 为 2。随后 `aster_pcm_open` 和 `aster_pcm_write` 通过媒体域操作 PCM 流。

参数 `a` 至 `e` 的含义取决于操作。PCM 调用依次传入句柄、输入偏移、输入字节数、输出偏移和输出字节数。未使用的缓冲区传 `(0, 0)`，输入与输出范围不能重叠。短参数可直接传递，长参数由 SDK 打包。入口声明和结构见 [services.h](../include/aster/services.h)，签名和操作表见 [api.json](../contract/api.json)。

### 读取单调时钟

应用直接使用 `uint32_t now = aster_time_now_ms();`。该函数通过系统域调用核心服务的操作 2，路由为 `0x00010102`，其余五个参数均为 0。入口直接返回毫秒数，无需输出缓冲区。按无符号数读取完整的 32 位返回值，使用 `(uint32_t)(now - previous)` 计算跨回绕的时间差。日历时间另用 `aster_time_get`。

## 查询服务

应用 ABI 版本与服务版本分开管理。查询 PCM 1.0 使用 `aster_svc_query(ASTER_SVC_PCM, ASTER_SVC_MAJOR, 0, &info)`。返回 `ASTER_OK` 后可读以下字段。

| 字段 | 用途 |
| --- | --- |
| `major`、`minor` | 宿主提供的服务版本。当前服务主版本是 1。 |
| `op_mask` | 位 N 置 1 表示支持操作 N。例如 `info.op_mask & (1u << ASTER_PCM_OPEN)` 检查打开操作。 |
| `max_io_bytes` | 单次传输上限。PCM 写入上限是 4096 字节，核心服务单次日志上限是 256 字节。 |

服务或操作缺失返回 `ASTER_ENOTSUP`，服务版本不匹配返回 `ASTER_EABI`。查询成功后仍需检查打开操作的返回值，权限不足会返回 `ASTER_EPERM`，设备被占用会返回 `ASTER_EBUSY`。

核心服务还提供 `aster_svc_log` 和 `aster_svc_exit`。应用请求退出后应立即从回调返回。

## P4C5 实时 PCM 输出

鱼鹰 P4C5 支持一个实时 PCM 主流。应用声明 `audio-out` 能力和 `pcm` 权限。其他设备先查询服务，可选声音应在服务缺失时关闭此功能。播放已有 MP3 字节流见[压缩音频流](audio-stream.md)，播放 WAV 音效见[连续音效](continuous-audio.md)。

- `aster_pcm_open(&config, &handle)` 成功返回 0，并写入正数句柄。输入为有符号 16 位小端 PCM，采样率选 16000、24000、32000、44100 或 48000 Hz。单声道每帧 2 字节，双声道按左右交错排列，每帧 4 字节。P4C5 将双声道取平均，按 48 kHz 输出。
- `capacity_frames` 为 256 至 4096 个输入帧，`prefill_frames` 为 1 至容量。队列达到预填量后开始播放。16 kHz 下预填 640 帧相当于 40 ms 的输入数据，实际出声延迟还取决于调度和硬件缓冲。
- `aster_pcm_write(handle, samples, bytes)` 每次提交 1 至 4096 字节且必须包含完整帧。返回正数表示已复制的**字节数**。短写时保留未接受的部分，`ASTER_EAGAIN` 时留到下一次事件再试。空写或半帧返回 `ASTER_EINVAL`。
- `aster_pcm_finish(handle)` 停止接收数据，剩余帧不足预填量也会播放。正常排空期间再次写入返回 `ASTER_EPIPE`。在后续事件调用 `aster_pcm_status`，等到 `ASTER_PCM_DRAINED` 再关闭。
- `aster_pcm_close(handle)` 立即使句柄失效并丢弃未消费的数据。取消播放时可以直接关闭。发生错误也应关闭，失效句柄返回 `ASTER_EBADF`。句柄仅属于当前应用实例。

`aster_pcm_status_t` 的 `state` 依次取 `ASTER_PCM_PREFILL`、`ASTER_PCM_PLAYING`、`ASTER_PCM_DRAINING`、`ASTER_PCM_DRAINED` 或 `ASTER_PCM_ERROR`。出错时读取有符号的 `last_error`。欠载后重新预填，`underruns` 统计软件队列欠载次数。`capacity_frames`、`queued_frames`、`accepted_frames` 和 `consumed_frames` 都以输入帧计，累计计数按 32 位无符号数回绕。`output_rate` 是输出采样率。队列为空时硬件可能还在输出，因此完成判断要看状态。

## 示例程序

在空工程中保存以下 `app.toml` 和 `src/main.c`。示例播放半秒低幅度测试音，按帧事件推进，每次最多写一块。音频被占用或服务缺失时，初始化会将错误返回给运行时。

```toml
[app]
id = "com.example.pcm"
name = "PCM"
version = "1.0.0"
abi = "5.0.0"
abi_min = "5.0"
requires = ["audio-out"]
permissions = ["pcm"]
supported_boards = ["osptek-p4-st7102"]
aot = true

[sdk]
target = "riscv"
```

```c
#include <aster/aster.h>

static aster_handle_t stream;
static int16_t samples[8000];
static uint32_t sent;

ASTER_APP_EXPORT int aster_app_init(void)
{
    aster_svc_info_t info;
    int rc = aster_svc_query(ASTER_SVC_PCM, ASTER_SVC_MAJOR, 0, &info);
    if (rc < 0) return rc;
    uint32_t ops = (1u << ASTER_PCM_OPEN) | (1u << ASTER_PCM_WRITE) |
                   (1u << ASTER_PCM_STATUS) | (1u << ASTER_PCM_FINISH) |
                   (1u << ASTER_PCM_CLOSE);
    if ((info.op_mask & ops) != ops || info.max_io_bytes < 4096)
        return ASTER_ENOTSUP;
    for (int i = 0; i < 8000; ++i) {
        int phase = i % 32;
        samples[i] = (int16_t)(128 * (phase < 16 ? phase - 8 : 24 - phase));
    }
    const aster_pcm_config_t config = {
        .rate = 16000, .channels = 1, .capacity_frames = 2048, .prefill_frames = 640
    };
    return aster_pcm_open(&config, &stream);
}

static void release_stream(void)
{
    if (stream) {
        (void)aster_pcm_close(stream);
        stream = 0;
    }
}

ASTER_APP_EXPORT void aster_app_event(const aster_event_t *event)
{
    if (event->type != ASTER_EVENT_FRAME || !stream) return;
    int rc;
    if (sent < sizeof(samples)) {
        uint32_t bytes = sizeof(samples) - sent;
        if (bytes > 4096) bytes = 4096;
        rc = aster_pcm_write(stream, samples + sent / sizeof(samples[0]), bytes);
        if (rc == ASTER_EAGAIN) return;
        if (rc < 0) goto done;
        sent += (uint32_t)rc;
        if (sent < sizeof(samples)) return;
        rc = aster_pcm_finish(stream);
        if (rc < 0) goto done;
    }
    aster_pcm_status_t status;
    rc = aster_pcm_status(stream, &status);
    if (rc < 0) goto done;
    if (status.state == ASTER_PCM_ERROR)
        rc = status.last_error;
    else if (status.state != ASTER_PCM_DRAINED)
        return;
done:
    release_stream();
    aster_app_exit(rc);
}

ASTER_APP_EXPORT void aster_app_stop(void) { release_stream(); }
ASTER_APP_EXPORT void aster_app_destroy(void) { release_stream(); }
```
