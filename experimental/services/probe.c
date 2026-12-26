/* SPDX-License-Identifier: MIT
 * One binary per case. Drive all work from FRAME events, including the
 * deliberate faults. Use the SDK's typed calls except for negative tests.
 */
#include <stddef.h>
#include <aster/app.h>
#include <aster/error.h>
#include <aster/services.h>
#include "aster_printf.h"

#ifndef PROBE_NAME
#error "Select a probe with experimental/services/build_probes.py"
#endif

/* Resolve the SDK formatter's %s helper locally to keep the import set exact. */
__attribute__((weak)) size_t strlen(const char *s)
{
	size_t n = 0;
	while (s[n]) {
		++n;
	}
	return n;
}

#define REPORT(format, ...) do { \
	char msg[192]; \
	int len = aster_snprintf(msg, sizeof(msg), "svc " PROBE_NAME " " format "\n", ##__VA_ARGS__); \
	report(msg, (uint32_t)len); \
} while (0)

static void report(const char *msg, uint32_t len)
{
	if (aster_svc_log(msg, len) != ASTER_OK) {
		__builtin_trap();
	}
}

static int failed(int line, int got, int want)
{
	REPORT("FAIL line=%d got=%d want=%d", line, got, want);
	return ASTER_EIO;
}

#define EXPECT(expr, want) do { \
	int actual = (int)(expr); \
	if (actual != (int)(want)) return failed(__LINE__, actual, (int)(want)); \
} while (0)

enum { MORE = 1 };

#if defined(PROBE_CORE)
static int check_core(void)
{
	aster_svc_info_t info;
	EXPECT(aster_svc_query(ASTER_SVC_CORE, 1, 0, &info), ASTER_OK);
	EXPECT(info.major, 1);
	EXPECT(info.minor, 0);
	EXPECT(info.op_mask, 0x1e);
	EXPECT(info.max_io_bytes, 256);
	EXPECT(aster_svc_query(ASTER_SVC_PCM, 1, 0, &info), ASTER_OK);
	EXPECT(info.major, 1);
	EXPECT(info.minor, 0);
	EXPECT(info.op_mask, 0x3e);
	EXPECT(info.max_io_bytes, 4096);
	EXPECT(aster_svc_query(0xffff, 1, 0, &info), ASTER_ENOTSUP);
	EXPECT(aster_svc_query(ASTER_SVC_PCM, 2, 0, &info), ASTER_EABI);
	EXPECT(aster_svc_query(ASTER_SVC_CORE, 1, 1, &info), ASTER_EABI);

	uint32_t now = aster_svc_route(ASTER_SVC_CORE, 1, ASTER_SVC_NOW_MS);
	uint32_t query = aster_svc_route(ASTER_SVC_CORE, 1, ASTER_SVC_QUERY);
	uint32_t data[4] = {ASTER_SVC_CORE, 1, 0, 0};
	uint32_t off = (uintptr_t)data;
	uint32_t out = (uintptr_t)&info;
	EXPECT(aster_sys_call(aster_svc_route(ASTER_SVC_CORE, 2, ASTER_SVC_NOW_MS),
			      0, 0, 0, 0, 0), ASTER_EABI);
	EXPECT(aster_sys_call(now, 1, 0, 0, 0, 0), ASTER_EINVAL);
	EXPECT(aster_sys_call(now, 0, 1, 0, 0, 0), ASTER_EINVAL);
	EXPECT(aster_sys_call(now, 0, 0, 1, 0, 0), ASTER_EINVAL);
	EXPECT(aster_sys_call(now, 0, 0, 0, 1, 0), ASTER_EINVAL);
	EXPECT(aster_sys_call(now, 0, 0, 0, 0, 1), ASTER_EINVAL);
	EXPECT(aster_sys_call(now, 0, 0, 0, off, 4), ASTER_EINVAL);
	EXPECT(aster_sys_call(query, 0, off, 12, UINT32_MAX - 1, 16), ASTER_EINVAL);
	EXPECT(aster_sys_call(query, 0, off, 12, 0, 16), ASTER_EINVAL);
	EXPECT(aster_sys_call(query, 0, off, 12, out, 15), ASTER_EINVAL);
	EXPECT(aster_sys_call(query, 0, UINT32_MAX - 7, 12, out, 16), ASTER_EINVAL);
	EXPECT(aster_sys_call(query, 0, off, 12, off, 16), ASTER_EINVAL);
	/* A valid route sent to another domain must fail before any side effect. */
	uint32_t close = aster_svc_route(ASTER_SVC_PCM, 1, ASTER_PCM_CLOSE);
	EXPECT(aster_sys_call(close, 0, 0, 0, 0, 0), ASTER_ENOTSUP);
	EXPECT(aster_storage_call(now, 0, 0, 0, 0, 0), ASTER_ENOTSUP);
	EXPECT(aster_hw_call(now, 0, 0, 0, 0, 0), ASTER_ENOTSUP);
	EXPECT(aster_gfx_call(now, 0, 0, 0, 0, 0), ASTER_ENOTSUP);
	EXPECT(aster_media_call(now, 0, 0, 0, 0, 0), ASTER_ENOTSUP);
	EXPECT(aster_net_call(now, 0, 0, 0, 0, 0), ASTER_ENOTSUP);
	aster_pcm_status_t status;
	EXPECT(aster_pcm_status(0x7fffffff, &status), ASTER_EBADF);
	REPORT("query=ok version=ok bounds=ok handle=ok domains=6");
	return ASTER_OK;
}

static int step(void)
{
	enum { ROUNDS = 5, CALLS = 4096 };
	static uint32_t round;
	if (!round && check_core() != ASTER_OK) {
		return ASTER_EIO;
	}
	uint32_t begin = aster_time_now_ms(), end;
	for (unsigned i = 0; i < CALLS; ++i) {
		end = aster_time_now_ms();
	}
	++round;
	REPORT("bench round=%u calls=%u ms=%u", round, (unsigned)CALLS, end - begin);
	return round < ROUNDS ? MORE : ASTER_OK;
}
#else

#if defined(PROBE_STEREO)
enum { RATE = 44100, CHANNELS = 2 };
#else
enum { RATE = 16000, CHANNELS = 1 };
#endif
enum { CAPACITY = 2048, FRAME_BYTES = CHANNELS * 2 };
static const aster_pcm_config_t config = {RATE, CHANNELS, CAPACITY, CAPACITY};
static aster_handle_t stream;

#if defined(PROBE_DENY)
static int step(void)
{
	EXPECT(aster_pcm_open(&config, &stream), ASTER_EPERM);
	EXPECT(stream, 0);
	REPORT("open=EPERM");
	return ASTER_OK;
}
#else
static const int16_t silence[4096 / sizeof(int16_t)];

/* Lock contention can cause EAGAIN before the ring is full. Each call
 * below leaves enough state to resume the same operation on a later frame. */
#define EXPECT_READY(call, want) do { \
	int result = (call); \
	if (result == ASTER_EAGAIN) return MORE; \
	EXPECT(result, want); \
} while (0)

#if defined(PROBE_SPIN) || defined(PROBE_TRAP)
static int step(void)
{
	static unsigned ticks;
	if (++ticks > 240) {
		return failed(__LINE__, ASTER_ETIMEDOUT, ASTER_OK);
	}
	if (!stream) {
		EXPECT_READY(aster_pcm_open(&config, &stream), ASTER_OK);
		EXPECT((int32_t)stream > 0, 1);
	}
	EXPECT_READY(aster_pcm_write(stream, silence, sizeof(silence)), sizeof(silence));
	REPORT("ARMED");
	/* Keep the live handle. Only runtime teardown may release it. */
#if defined(PROBE_SPIN)
	static volatile uint32_t counter;
	for (;;) {
		++counter;
	}
#else
	__builtin_trap();
#endif
}
#else
enum { TOTAL_FRAMES = RATE / 2 };
static uint32_t accepted, short_writes, retries;
static aster_handle_t stale;

static int reopen(void)
{
	int rc = aster_pcm_open(&config, &stream);
	if (rc == ASTER_EBUSY || rc == ASTER_EAGAIN) {
		return MORE;
	}
	EXPECT(rc, ASTER_OK);
	EXPECT((int32_t)stream > 0 && stream != stale, 1);
	aster_pcm_status_t s;
	EXPECT(aster_pcm_status(stale, &s), ASTER_EBADF);
	EXPECT(aster_pcm_write(stale, silence, FRAME_BYTES), ASTER_EBADF);
	EXPECT(aster_pcm_finish(stale), ASTER_EBADF);
	EXPECT(aster_pcm_close(stale), ASTER_EBADF);
	EXPECT(aster_pcm_status(stream, &s), ASTER_OK);
	EXPECT(s.state, ASTER_PCM_PREFILL);
	EXPECT(s.accepted_frames, 0);
	EXPECT(aster_pcm_close(stream), ASTER_OK);
	stream = 0;
	REPORT("reopen=ok stale=EBADF");
	return ASTER_OK;
}

static int step(void)
{
	static unsigned ticks;
	aster_pcm_status_t s;
	if (++ticks > 240) {
		return failed(__LINE__, ASTER_ETIMEDOUT, ASTER_OK);
	}
	if (stale) {
		return reopen();
	}
	if (!stream) {
		EXPECT_READY(aster_pcm_open(&config, &stream), ASTER_OK);
		EXPECT((int32_t)stream > 0, 1);
	}
	/* Leave exactly 512 frames free before playback starts. The next
	 * full block must be short for both one and two channels. */
	if (!accepted) {
		EXPECT_READY(aster_pcm_write(stream, silence, FRAME_BYTES - 1), ASTER_EINVAL);
		EXPECT_READY(aster_pcm_write(stream, silence, 1024 * FRAME_BYTES), 1024 * FRAME_BYTES);
		accepted = 1024;
	}
	if (accepted == 1024) {
		EXPECT_READY(aster_pcm_write(stream, silence, 512 * FRAME_BYTES), 512 * FRAME_BYTES);
		accepted = 1536;
	}
	if (accepted == 1536) {
		EXPECT(aster_pcm_status(stream, &s), ASTER_OK);
		EXPECT(s.state, ASTER_PCM_PREFILL);
		EXPECT(s.capacity_frames, CAPACITY);
		EXPECT(s.queued_frames, 1536);
		EXPECT(s.consumed_frames, 0);
		EXPECT_READY(aster_pcm_write(stream, silence, sizeof(silence)), 512 * FRAME_BYTES);
		accepted = CAPACITY;
		short_writes = 1;
	}

	if (accepted < TOTAL_FRAMES) {
		/* Every frame contains zeros, so the unwritten suffix can always
		 * be retried from silence[0]. Bound work per event. */
		for (unsigned i = 0; i < 4 && accepted < TOTAL_FRAMES; ++i) {
			uint32_t bytes = (TOTAL_FRAMES - accepted) * FRAME_BYTES;
			if (bytes > sizeof(silence)) {
				bytes = sizeof(silence);
			}
			int n = aster_pcm_write(stream, silence, bytes);
			if (n == ASTER_EAGAIN) {
				++retries;
				break;
			}
			if (n <= 0 || (uint32_t)n > bytes || n % FRAME_BYTES) {
				return failed(__LINE__, n, (int)bytes);
			}
			accepted += (uint32_t)n / FRAME_BYTES;
			short_writes += (uint32_t)n < bytes;
		}
		if (accepted == TOTAL_FRAMES) {
			EXPECT(aster_pcm_finish(stream), ASTER_OK);
		}
	}
	EXPECT(aster_pcm_status(stream, &s), ASTER_OK);
	EXPECT(s.last_error, ASTER_OK);
	EXPECT(s.accepted_frames, accepted);
	EXPECT(s.queued_frames <= CAPACITY && s.consumed_frames <= accepted, 1);
	if (s.state != ASTER_PCM_DRAINED) {
		EXPECT(s.state >= ASTER_PCM_PREFILL && s.state <= ASTER_PCM_DRAINING, 1);
		return MORE;
	}
	EXPECT(s.queued_frames, 0);
	EXPECT(s.accepted_frames, TOTAL_FRAMES);
	EXPECT(s.consumed_frames, s.accepted_frames);
	EXPECT(s.output_rate > 0, 1);
	REPORT("drained accepted=%u consumed=%u short=%u again=%u underruns=%u output_hz=%u",
	       accepted, s.consumed_frames, short_writes, retries, s.underruns, s.output_rate);
	EXPECT(aster_pcm_close(stream), ASTER_OK);
	stale = stream;
	stream = 0;
	return reopen();
}

ASTER_APP_EXPORT void aster_app_stop(void)
{
	if (stream) {
		aster_pcm_close(stream);
		stream = 0;
	}
}
#endif
#endif
#endif

ASTER_APP_EXPORT int aster_app_init(void)
{
	return ASTER_OK;
}

ASTER_APP_EXPORT void aster_app_event(const aster_event_t *event)
{
	if (event->type != ASTER_EVENT_FRAME) {
		return;
	}
	int rc = step();
	if (rc == MORE) {
		return;
	}
	if (rc == ASTER_OK) {
		REPORT("PASS");
	}
	if (aster_svc_exit(rc) != ASTER_OK) {
		__builtin_trap();
	}
}
