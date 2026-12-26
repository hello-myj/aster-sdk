/* SPDX-License-Identifier: MIT */
#ifndef ASTER_VIDEO_H
#define ASTER_VIDEO_H

#include <stdint.h>
#include <aster/error.h>

#ifdef __cplusplus
extern "C" {
#endif

/* One session per guest. The player owns the decoder until stop/end.
 * All calls are synchronous and must run serially on the app thread. */
enum {
    ASTER_VIDEO_WAIT = 0,
    ASTER_VIDEO_FRAME = 1,
    ASTER_VIDEO_END = 2,
    ASTER_H264_NAL_BYTES = 131072,
    ASTER_H264_POOL_BYTES = 1179648,
    ASTER_H264_MAX_WIDTH = 480,
    ASTER_H264_MAX_HEIGHT = 320
};

typedef struct {
    const uint16_t *pixels; /* packed RGB565, valid until next decode or close */
    uint32_t width, height;
    uint32_t index, pts_ms, duration_ms;
} aster_video_frame_t;

/* Pull raw Annex B from any synchronous source. Return bytes supplied,
 * 0 only at EOF, or a negative ASTER error. The caller owns the source. */
typedef int32_t (*aster_h264_read_t)(void *source, void *data, uint32_t capacity);
int32_t aster_h264_open(aster_h264_read_t read, void *source, uint32_t fallback_fps);
/* FRAME, END, WAIT (bounded work exhausted), or negative. Close on error. */
int32_t aster_h264_next(aster_video_frame_t *out);
uint32_t aster_h264_pool_used(void);
void aster_h264_close(void);

/* Play a sandboxed path with an optional, explicit 16 kHz mono S16LE
 * sidecar. Use (NULL, 0) for silent playback. Lengths exclude the NUL.
 * fps is the 1..30 fallback for streams without VUI timing. */
int32_t aster_video_open(const char *path, uint32_t bytes,
                         const char *pcm_path, uint32_t pcm_bytes, uint32_t fps);
/* Supply monotonic milliseconds modulo 2^32 from aster_time_now_ms().
 * Call on every app frame. WAIT leaves out unchanged. END and negative
 * decode/I/O failures automatically release the session. */
int32_t aster_video_tick(uint32_t now_ms, aster_video_frame_t *out);
int32_t aster_video_pause(uint32_t now_ms);
int32_t aster_video_resume(uint32_t now_ms);
/* An unavailable or busy PCM service at open/resume selects silent playback.
 * Returns 1 for an attached sidecar, including while paused, otherwise 0. */
int32_t aster_video_has_audio(void);
void aster_video_stop(void);

#ifdef __cplusplus
}
#endif
#endif
