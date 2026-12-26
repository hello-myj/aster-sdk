# Aster 视频库

这个可选的 C 库把 H.264 软解码器与文件播放器分开。编译时生成一个 wasm32 静态库，链接时只保留调用到的代码。解码层不依赖宿主服务，播放器使用 ABI 5 的文件和 PCM 服务。图像提交由应用负责。

## 构建与许可

使用 Python 3.11+，设置 `ASTER_WASI_SDK` 指向包含 `bin/clang` 和 `bin/llvm-ar` 的工具链目录。在 SDK 根目录运行以下命令。

```sh
python lib/video/prepare.py --output build/video --download
python lib/video/prepare.py --output build/video
```

第一条命令只下载 [h264bsd 的指定提交](https://github.com/oneam/h264bsd/tree/42bcb5d753ad86d84903354bf3c68423c28adb7b) 中所需的 C 源文件、头文件与许可。每次构建都按 `h264bsd.sha256` 逐个校验。第二条命令只使用本地缓存。也可以按照校验清单的目录结构把依赖预置到输出目录的 `h264bsd/` 下。不要提交缓存、生成的头文件副本或二进制产物。

本目录的 Aster 代码采用 MIT 许可。上游解码核心采用 Apache-2.0，附加代码采用 MIT。随使用此库的产品保留输出目录中 `h264bsd/LICENSE.md` 的完整声明及 [Apache-2.0 许可全文](https://www.apache.org/licenses/LICENSE-2.0.txt)。上游源码保持原样，构建脚本用独立的头文件将其内存分配重定向到有上限的存储区。

若应用与 `build/` 同级，向 `app.toml` 添加以下构建配置。应用源码包含 `<aster_video.h>`。文件播放器需要 `fs`，读取共享 SD 卡还需要 `sd`，使用音轨时加入 `pcm`。

```toml
[build]
includes = ["../build/video/include"]
ldflags = ["../build/video/libaster_video.a"]
```

## 逐帧解码

同一 WASM 实例一次只运行一个解码会话或一个播放器会话。所有函数由应用事件线程串行调用。调用者向 `aster_h264_open(read, context, fallback_fps)` 传入同步读取回调。回调写入至多 `capacity` 字节，返回实际数量、文件结束时的 0 或负的 `ASTER_*` 错误码。支持短读。应用自行管理数据源。

每个事件调用一次 `aster_h264_next(&frame)`。返回 `ASTER_VIDEO_FRAME` 时，`frame.pixels` 指向连续、小端的 RGB565 数据，每行 `frame.width` 个像素。需要持有到下一次解码之后的图像应复制到应用自己的缓冲区。`index` 从 0 开始，`pts_ms` 和 `duration_ms` 给出当前帧相对首帧的时间和持续时间。返回 `ASTER_VIDEO_WAIT` 时在下一个事件重试。返回 `ASTER_VIDEO_END` 或负值时调用 `aster_h264_close()`。主动取消也要调用它。关闭会回收整个存储区。

## 文件播放

```c
#include <aster/aster.h>
#include <aster_video.h>

static const char path[] = "/sd/demo.h264";

int start_video(void)
{
    return aster_video_open(path, sizeof(path) - 1, NULL, 0, 15);
}

/* 每次 ASTER_EVENT_FRAME 调用，示例使用至少 480×320 的 RGB565 表面。 */
int draw_video(aster_handle_t surface)
{
    aster_video_frame_t f;
    int rc = aster_video_tick(aster_time_now_ms(), &f);
    if (rc == ASTER_VIDEO_FRAME) {
        int r = aster_surface_flush(surface, f.pixels, 0, 0, f.width, f.height, f.width);
        if (r < 0) {
            aster_video_stop();
            return r;
        }
    }
    return rc;
}
```

播放时可调用 `aster_video_pause(now_ms)`、`aster_video_resume(now_ms)`。暂停会释放 PCM 输出通道，按已消耗的样本数定位音频文件。主动停止、退出应用或丢弃播放任务时调用 `aster_video_stop()`。播放结束、解码或 I/O 失败会自动关闭会话。关闭操作可以重复调用。播放器占有解码器期间不要混用底层 API。

第三、四个参数可改为音轨路径与字节数，输入为 16 kHz 单声道原始 S16LE。播放器根据 PCM 已消耗的帧数计时，保留部分写入的余量，遇到 `ASTER_EAGAIN` 后等待下一次事件。音轨先结束时排空缓冲并切回单调时钟。视频先结束时截断多出的音频。每次事件最多解码一帧，解码速度低于片源帧率时可能落后于音轨。

音频读取允许拆开一个采样，只有到文件末尾仍剩一个字节时才报告损坏。打开或恢复时遇到通道占用、设备缺失或 PCM 不可用，会继续静音播放视频。可以用 `aster_video_has_audio()` 查询当前音轨是否仍附着。

## 输入和资源边界

- Annex B 裸流，8 位 YUV420，逐行 Baseline，单切片 I/P 帧，从 IDR 开始。POC 类型 0 或 2，参考帧至多 3 张。使用单组固定 SPS、PPS，允许重复相同参数。支持三字节、四字节起始码。
- 编码尺寸最大 480×320。按 SPS 裁切可见区域，像素按 1:1 处理。默认 BT.601，VUI 标记 BT.709 时使用对应矩阵。按 VUI 的时钟比例生成恒定帧率时间戳，无时钟参数时用调用者提供的 1–30 fps。裸流没有容器时间戳。
- 单个 NAL 至多 128 KiB，SPS 和 PPS 各限 512 字节。每次解码调用最多读取 32 次，每次 4096 字节，并处理最多 16 个 NAL。固定分配池 1152 KiB，RGB565 帧缓冲 300 KiB。`aster_h264_pool_used()` 返回当前池使用量。解码探针使用 2 MiB 固定线性内存。应用另需给表面、栈等留出空间。
- 仅解码自己生成或可信来源的内容。对不支持的流或可检测的数据损坏返回错误。若文件恰好在完整图片处截短，裸流没有总帧数可以判断是否缺帧。
