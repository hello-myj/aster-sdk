/* SPDX-License-Identifier: MIT */
#include "aster_video.h"
#include "aster_libc.h"
#include "h264bsd_decoder.h"
#include "h264bsd_byte_stream.h"
#include "h264bsd_vlc.h"

/* One immutable pair of parameter sets per stream. This means the codec
 * allocates all its pictures once. All allocations belong to the same
 * lifetime, including partially initialized data on a decode failure. */
static _Alignas(16) uint8_t pool[ASTER_H264_POOL_BYTES];
static uint8_t input[4096], nal[ASTER_H264_NAL_BYTES + 16];
static uint16_t rgb[ASTER_H264_MAX_WIDTH * ASTER_H264_MAX_HEIGHT];
static struct {
    storage_t codec;
    aster_h264_read_t read;
    void *source;
    uint32_t pos, size, length, zeros;
    int started, eof, failed;
    uint32_t used, frames, rate, tick;
    uint64_t clock;
    uint8_t params[2][512];
    uint32_t param_size[2];
    uint32_t pitch, rows, left, top, width, height;
    int full, hd;
} d;

void *aster_h264_alloc(size_t n)
{
    if (!n || n > sizeof(pool) - d.used) {
        d.failed = ASTER_ENOMEM;
        return NULL;
    }
    void *p = pool + d.used;
    d.used += ((uint32_t)n + 15u) & ~15u;
    return p;
}

void aster_h264_free(void *p) { (void)p; }
uint32_t aster_h264_pool_used(void) { return d.used; }

void aster_h264_close(void)
{
    /* Reclaim the entire arena, even if h264bsd returned mid-allocation. */
    memset(&d, 0, sizeof(d));
}

int32_t aster_h264_open(aster_h264_read_t read, void *source, uint32_t fps)
{
    if (d.read) return ASTER_EBUSY;
    if (!read || !fps || fps > 30) return ASTER_EINVAL;
    d.read = read;
    d.source = source;
    d.tick = 1;
    d.rate = fps;
    if (h264bsdInit(&d.codec, 1)) {
        aster_h264_close();
        return ASTER_ENOMEM;
    }
    return ASTER_OK;
}

/* Check dimensions before even the decoder's level/DPB arithmetic.
 * Use the same RBSP reader as the codec, on a private copy because it
 * removes emulation-prevention bytes in place. */
static int check_params(unsigned kind)
{
    uint8_t data[sizeof(d.params[0])];
    strmData_t bits;
    u32 used, id, order, refs, w, h;
    memcpy(data, nal, d.length);
    if (h264bsdExtractNalUnit(data, d.length, &bits, &used) ||
        h264bsdFlushBits(&bits, 8)) return ASTER_ECORRUPT;
    if (kind == 1) {
        u32 groups, sps;
        if (h264bsdDecodeExpGolombUnsigned(&bits, &id) ||
            h264bsdDecodeExpGolombUnsigned(&bits, &sps) ||
            h264bsdFlushBits(&bits, 2) ||
            h264bsdDecodeExpGolombUnsigned(&bits, &groups)) return ASTER_ECORRUPT;
        return groups ? ASTER_ENOTSUP : 0;
    }
    if (h264bsdGetBits(&bits, 8) != 66) return ASTER_ENOTSUP; /* Baseline */
    if (h264bsdFlushBits(&bits, 16) ||
        h264bsdDecodeExpGolombUnsigned(&bits, &id) ||
        h264bsdDecodeExpGolombUnsigned(&bits, &w) ||
        h264bsdDecodeExpGolombUnsigned(&bits, &order)) return ASTER_ECORRUPT;
    if (order != 2 && order != 0) return ASTER_ENOTSUP;
    if ((!order && h264bsdDecodeExpGolombUnsigned(&bits, &w)) ||
        h264bsdDecodeExpGolombUnsigned(&bits, &refs) ||
        h264bsdFlushBits(&bits, 1) ||
        h264bsdDecodeExpGolombUnsigned(&bits, &w) ||
        h264bsdDecodeExpGolombUnsigned(&bits, &h)) return ASTER_ECORRUPT;
    if (refs > 3 || w >= ASTER_H264_MAX_WIDTH / 16 || h >= ASTER_H264_MAX_HEIGHT / 16 ||
        h264bsdGetBits(&bits, 1) != 1) return ASTER_ENOTSUP;
    return 0;
}

static int activate(void)
{
    const seqParamSet_t *sps = d.codec.activeSps;
    if (!sps || sps->profileIdc != 66 || sps->numRefFrames > 3 ||
        !sps->picWidthInMbs || sps->picWidthInMbs > ASTER_H264_MAX_WIDTH / 16 ||
        !sps->picHeightInMbs || sps->picHeightInMbs > ASTER_H264_MAX_HEIGHT / 16)
        return ASTER_ENOTSUP;
    d.pitch = sps->picWidthInMbs * 16;
    d.rows = sps->picHeightInMbs * 16;
    d.width = d.pitch;
    d.height = d.rows;
    if (sps->frameCroppingFlag) {
        uint64_t dx = (uint64_t)sps->frameCropLeftOffset + sps->frameCropRightOffset;
        uint64_t dy = (uint64_t)sps->frameCropTopOffset + sps->frameCropBottomOffset;
        if (2 * dx >= d.pitch || 2 * dy >= d.rows) return ASTER_ECORRUPT;
        d.left = 2 * sps->frameCropLeftOffset;
        d.top = 2 * sps->frameCropTopOffset;
        d.width -= 2 * dx;
        d.height -= 2 * dy;
    }
    d.full = h264bsdVideoRange(&d.codec) != 0;
    d.hd = h264bsdMatrixCoefficients(&d.codec) == 1;
    const vuiParameters_t *v = sps->vuiParameters;
    if (v && v->timingInfoPresentFlag) {
        uint64_t tick = 2ull * v->numUnitsInTick;
        if (!tick || tick > v->timeScale || tick * 30 < v->timeScale) return ASTER_ENOTSUP;
        d.tick = (uint32_t)tick;
        d.rate = v->timeScale;
    }
    return 0;
}

static inline unsigned clamp(int n)
{
    return n < 0 ? 0 : n > 255 ? 255 : (unsigned)n;
}

/* I420, BT.601 by default or BT.709 when signalled. The chroma term
 * is shared by adjacent pixels. Use the coded stride before cropping. */
static void convert(const uint8_t *y)
{
    unsigned plane = d.pitch * d.rows;
    const uint8_t *u = y + plane, *v = u + plane / 4;
    unsigned out = 0;
    int y0 = d.full ? 0 : 16, scale = d.full ? 256 : 298;
    int rv = d.full ? (d.hd ? 403 : 359) : (d.hd ? 459 : 409);
    int gu = d.full ? (d.hd ? 48 : 88) : (d.hd ? 55 : 100);
    int gv = d.full ? (d.hd ? 120 : 183) : (d.hd ? 136 : 208);
    int bu = d.full ? (d.hd ? 475 : 454) : (d.hd ? 541 : 516);
    for (unsigned row = d.top; row < d.top + d.height; ++row) {
        unsigned luma = row * d.pitch + d.left;
        unsigned chroma = (row / 2 * d.pitch + d.left) / 2;
        for (unsigned x = 0; x < d.width; x += 2, ++chroma) {
            int cb = u[chroma] - 128, cr = v[chroma] - 128;
            int r = rv * cr, g = -gu * cb - gv * cr, b = bu * cb;
            for (unsigned i = 0; i < 2; ++i) {
                int l = scale * (y[luma++] - y0) + 128;
                rgb[out++] = ((clamp((l + r) >> 8) & 248) << 8) |
                             ((clamp((l + g) >> 8) & 252) << 3) | (clamp((l + b) >> 8) >> 3);
            }
        }
    }
}

static int decode(aster_video_frame_t *out)
{
    if (d.length < 2 || (nal[0] & 128)) return ASTER_ECORRUPT;
    unsigned type = nal[0] & 31;
    if (type == 6 || (type >= 9 && type <= 12)) return ASTER_VIDEO_WAIT;
    if (type == 7 || type == 8) {
        unsigned k = type - 7;
        if (d.length > sizeof(d.params[k])) return ASTER_EMSGSIZE;
        if (d.param_size[k]) {
            if (d.length != d.param_size[k] || memcmp(d.params[k], nal, d.length))
                return ASTER_ENOTSUP;
            return ASTER_VIDEO_WAIT;
        }
        int status = check_params(k);
        if (status < 0) return status;
        d.param_size[k] = d.length;
        memcpy(d.params[k], nal, d.length);
    } else {
        if (type != 1 && type != 5) return ASTER_ENOTSUP;
        if (!d.param_size[0] || !d.param_size[1] || (!d.frames && type != 5))
            return ASTER_ECORRUPT;
        if (!(nal[1] & 128)) return ASTER_ENOTSUP; /* first_mb_in_slice must be zero */
    }
    u32 used = 0;
    u32 status = h264bsdDecode(&d.codec, nal, d.length, d.frames, &used);
    if (status == H264BSD_HDRS_RDY && !used) {
        int rc = activate();
        if (rc < 0) return rc;
        /* Header activation needs exactly one retry with the same input. */
        status = h264bsdDecode(&d.codec, nal, d.length, d.frames, &used);
    }
    if (d.failed || status == H264BSD_MEMALLOC_ERROR) return ASTER_ENOMEM;
    if (used != d.length) return ASTER_ECORRUPT;
    if (type == 7 || type == 8) return status == H264BSD_RDY ? 0 : ASTER_ECORRUPT;
    if (status != H264BSD_PIC_RDY || !d.width) return ASTER_ECORRUPT;
    u32 id, idr, errors;
    const uint8_t *data = h264bsdNextOutputPicture(&d.codec, &id, &idr, &errors);
    if (!data || errors || id != d.frames) return ASTER_ECORRUPT;
    convert(data);
    uint64_t pts = d.clock / d.rate;
    if (pts > UINT32_MAX - 1000) return ASTER_EMSGSIZE;
    d.clock += 1000ull * d.tick;
    *out = (aster_video_frame_t){rgb, d.width, d.height, d.frames++, (uint32_t)pts,
                                 (uint32_t)(d.clock / d.rate - pts)};
    return ASTER_VIDEO_FRAME;
}

/* Delayed zero runs let either start-code length cross read boundaries.
 * Budget both short reads and metadata so a tick cannot spin at EOF. */
static int scan(aster_video_frame_t *out)
{
    unsigned reads = 32, units = 16;
    while (units) {
        if (d.eof) return d.frames ? ASTER_VIDEO_END : ASTER_ECORRUPT;
        if (d.pos == d.size) {
            if (!reads--) return ASTER_VIDEO_WAIT;
            int32_t got = d.read(d.source, input, sizeof(input));
            if (got < 0) return got;
            if ((uint32_t)got > sizeof(input)) return ASTER_EIO;
            d.pos = 0;
            d.size = got;
            d.eof = !got;
        }
        if (!d.eof) {
            uint8_t b = input[d.pos++];
            if (b == 0) {
                if (++d.zeros > ASTER_H264_NAL_BYTES) return ASTER_EMSGSIZE;
                continue;
            }
            if (b != 1 || d.zeros < 2) {
                if (!d.started || d.zeros > 2) return ASTER_ECORRUPT;
                if (d.length + d.zeros >= ASTER_H264_NAL_BYTES) return ASTER_EMSGSIZE;
                while (d.zeros) {
                    nal[d.length++] = 0;
                    d.zeros--;
                }
                nal[d.length++] = b;
                continue;
            }
            d.zeros = 0;
            if (!d.started) {
                d.started = 1;
                continue;
            }
        }
        int status = decode(out);
        d.length = 0;
        units--;
        if (status != ASTER_VIDEO_WAIT) return status;
    }
    return ASTER_VIDEO_WAIT;
}

int32_t aster_h264_next(aster_video_frame_t *out)
{
    if (!d.read) return ASTER_ESTATE;
    if (!out) return ASTER_EINVAL;
    if (d.failed) return d.failed;
    int status = scan(out);
    if (status < 0) d.failed = status;
    return status;
}
