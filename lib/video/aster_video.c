/* SPDX-License-Identifier: MIT */
#include "aster_video.h"
#include "aster_libc.h"
#include <aster/fs.h>
#include <aster/services.h>

enum { PCM_RATE = 16000 };
static struct {
    aster_handle_t file, audio, pcm;
    uint32_t position, last, next;
    int active, started, paused, finishing;
    uint32_t base_samples, samples, offset, available, carry;
    int16_t buffer[2048];
} p;

static int32_t read_video(void *source, void *data, uint32_t n)
{
    return aster_fs_read(*(aster_handle_t *)source, data, n);
}

static void close_audio(void)
{
    if (p.pcm) aster_pcm_close(p.pcm);
    if (p.audio) aster_fs_close(p.audio);
    p.pcm = p.audio = 0;
}

static int open_pcm(void)
{
    const aster_pcm_config_t config = {PCM_RATE, 1, 4096, 1024};
    int rc = aster_pcm_open(&config, &p.pcm);
    if (rc == ASTER_EBUSY || rc == ASTER_ENOTSUP || rc == ASTER_ENODEV) {
        close_audio(); /* Resume from the same video position on the wall clock. */
        return ASTER_OK;
    }
    return rc;
}

int32_t aster_video_has_audio(void)
{
    return p.audio != 0;
}

void aster_video_stop(void)
{
    if (!p.active) return;
    close_audio();
    if (p.file) aster_fs_close(p.file);
    aster_h264_close();
    memset(&p, 0, sizeof(p));
}

static int finish(int result)
{
    aster_video_stop();
    return result;
}

int32_t aster_video_open(const char *path, uint32_t bytes, const char *audio,
                         uint32_t audio_bytes, uint32_t fps)
{
    if (!path || !bytes || (!!audio != !!audio_bytes)) return ASTER_EINVAL;
    int rc = aster_h264_open(read_video, &p.file, fps);
    if (rc < 0) return rc;
    p.active = 1;
    rc = aster_fs_open(path, bytes, ASTER_FS_O_RDONLY, &p.file);
    if (rc < 0) return finish(rc);
    if (audio) {
        rc = aster_fs_open(audio, audio_bytes, ASTER_FS_O_RDONLY, &p.audio);
        if (rc < 0) return finish(rc);
        rc = open_pcm();
        if (rc < 0) return finish(rc);
    }
    return 0;
}

/* Feed once per event. Keep partial writes intact and retry only on a
 * later tick. A short/empty sidecar drains before wall time takes over. */
static int feed(void)
{
    if (!p.pcm || p.finishing) return 0;
    if (p.offset == p.available) {
        /* Storage may split a sample between reads. Only a trailing byte
         * at EOF indicates a malformed S16LE track. */
        uint8_t *bytes = (uint8_t *)p.buffer;
        if (p.carry) bytes[0] = bytes[p.available];
        uint32_t space = sizeof(p.buffer) - p.carry;
        int n = aster_fs_read(p.audio, bytes + p.carry, space);
        if (n < 0) return n;
        if ((uint32_t)n > space || (!n && p.carry)) return ASTER_ECORRUPT;
        if (!n) {
            p.finishing = 1;
            return aster_pcm_finish(p.pcm);
        }
        p.offset = 0;
        uint32_t total = p.carry + (uint32_t)n;
        p.carry = total & 1;
        p.available = total - p.carry;
        if (!p.available) return 0;
    }
    uint32_t left = p.available - p.offset;
    int n = aster_pcm_write(p.pcm, p.buffer + p.offset / 2, left);
    if (n == ASTER_EAGAIN) return 0;
    if (n < 0) return n;
    if (!n || (n & 1) || (uint32_t)n > left) return ASTER_EIO;
    p.offset += n;
    return 0;
}

static int sync_clock(uint32_t now)
{
    if (p.pcm) {
        aster_pcm_status_t st;
        int rc = aster_pcm_status(p.pcm, &st);
        if (rc < 0) return rc;
        if (st.state == ASTER_PCM_ERROR) return st.last_error < 0 ? st.last_error : ASTER_EIO;
        if (st.consumed_frames > INT32_MAX / 2 - p.base_samples) return ASTER_EMSGSIZE;
        p.samples = p.base_samples + st.consumed_frames;
        p.position = p.samples / (PCM_RATE / 1000);
        if (st.state == ASTER_PCM_DRAINED) close_audio();
    } else if (p.started) {
        p.position += now - p.last;
    }
    p.last = now;
    return 0;
}

int32_t aster_video_tick(uint32_t now, aster_video_frame_t *out)
{
    if (!p.active) return ASTER_ESTATE;
    if (!out) return ASTER_EINVAL;
    if (p.paused) return ASTER_VIDEO_WAIT;
    int rc = sync_clock(now);
    if (rc < 0) return finish(rc);
    if (p.started) {
        rc = feed();
        if (rc < 0) return finish(rc);
        if (p.position < p.next) return ASTER_VIDEO_WAIT;
    }
    rc = aster_h264_next(out);
    if (rc == ASTER_VIDEO_WAIT) return rc;
    if (rc != ASTER_VIDEO_FRAME) return finish(rc);
    if (!p.started) {
        p.started = 1;
        rc = feed();
        if (rc < 0) return finish(rc);
    }
    p.next = out->pts_ms + out->duration_ms;
    return ASTER_VIDEO_FRAME;
}

int32_t aster_video_pause(uint32_t now)
{
    if (!p.active) return ASTER_ESTATE;
    if (p.paused) return 0;
    int rc = sync_clock(now);
    if (rc < 0) return finish(rc);
    /* PCM has no pause operation. Discard queued samples, then resume
     * exactly at the consumed sample, including any unwritten suffix. */
    if (p.pcm) {
        rc = aster_pcm_close(p.pcm);
        if (rc < 0) return finish(rc);
        p.pcm = 0;
        p.base_samples = p.samples;
        p.offset = p.available = p.carry = p.finishing = 0;
        rc = aster_fs_seek(p.audio, p.samples * 2, ASTER_FS_SEEK_SET);
        if (rc < 0) return finish(rc);
    }
    p.paused = 1;
    return 0;
}

int32_t aster_video_resume(uint32_t now)
{
    if (!p.active) return ASTER_ESTATE;
    if (!p.paused) return 0;
    if (p.audio) {
        int rc = open_pcm();
        if (rc < 0) return finish(rc);
    }
    p.last = now;
    p.paused = 0;
    return 0;
}
