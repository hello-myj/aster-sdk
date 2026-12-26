/* SPDX-License-Identifier: MIT
 * Revoke and restore PCM, then FS, while this app holds both resources.
 * No audio data is submitted. The file lives only in the app's sandbox.
 */
#include <aster/aster.h>

#define NOTE(text) aster_log(ASTER_LOG_INFO, text "\n", sizeof(text))
#define EXPECT(expr) do { if (!(expr)) { fail(__LINE__); return; } } while (0)

static const char path[] = "/cache/permission-test";
static const aster_pcm_config_t config = {16000, 1, 256, 128};
static aster_handle_t file, stream;
static unsigned step, frames;

static int open_file(aster_handle_t *out)
{
    return aster_fs_open(path, sizeof(path) - 1, ASTER_FS_O_RDWR | ASTER_FS_O_CREAT, out);
}

static void fail(unsigned line)
{
    NOTE("policy FAIL");
    aster_app_exit(-(int32_t)line);
}

int32_t aster_app_init(void)
{
    if (aster_audio_record(NULL, 0) != ASTER_EPERM ||
        aster_cam_read(NULL, 0) != ASTER_EPERM)
        return ASTER_EPERM;
    return open_file(&file);
}

void aster_app_event(const aster_event_t *event)
{
    if (event->type != ASTER_EVENT_FRAME)
        return;
    EXPECT(++frames < 60 * 90);
    aster_handle_t fresh = 0;
    aster_pcm_status_t status;
    int rc;
    switch (step) {
    case 0:
        rc = aster_pcm_open(&config, &stream);
        if (rc == ASTER_EAGAIN || rc == ASTER_EBUSY) return;
        EXPECT(rc == ASTER_OK && stream);
        NOTE("policy READY");
        break;
    case 1:
        rc = aster_pcm_status(stream, &status);
        if (!rc) return;
        EXPECT(rc == ASTER_EPERM && !aster_fs_seek(file, 0, ASTER_FS_SEEK_SET));
        NOTE("policy PCM_DENIED");
        break;
    case 2:
        rc = aster_pcm_status(stream, &status);
        if (rc == ASTER_EPERM) return;
        EXPECT(rc == ASTER_EBADF);
        rc = aster_pcm_open(&config, &fresh);
        if (rc == ASTER_EAGAIN || rc == ASTER_EBUSY) return;
        EXPECT(rc == ASTER_OK && fresh && fresh != stream);
        stream = fresh;
        NOTE("policy PCM_REOPENED");
        break;
    case 3:
        rc = aster_fs_read(file, NULL, 0);
        if (!rc || rc == ASTER_EPERM) return;
        EXPECT(rc == ASTER_EBADF && open_file(&fresh) == ASTER_EPERM);
        EXPECT(!aster_pcm_status(stream, &status));
        NOTE("policy FILE_DENIED");
        break;
    case 4:
        rc = open_file(&fresh);
        if (rc == ASTER_EPERM) return;
        EXPECT(rc == ASTER_OK && fresh && fresh != file);
        EXPECT(aster_fs_close(file) == ASTER_EBADF);
        file = fresh;
        EXPECT(!aster_pcm_close(stream));
        stream = 0;
        EXPECT(!aster_fs_close(file));
        file = 0;
        EXPECT(!aster_fs_unlink(path, sizeof(path) - 1));
        NOTE("policy PASS");
        aster_app_exit(0);
        break;
    }
    step++;
}

void aster_app_destroy(void)
{
    if (stream) aster_pcm_close(stream);
    if (file) aster_fs_close(file);
}
