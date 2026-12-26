/* SPDX-License-Identifier: MIT */
#include <aster_imports.h>
#include <aster_gfx_engine.h>

enum {
	SIDE = 480, COMMANDS = 256, FPS = 60,
	WARMUP = 16, BATCH = 32, FRAMES = 8 * BATCH, LIMIT_MS = 14000,
};

static aster_handle_t surface;
static aster_ge_t painter;
static aster_gfx_cmd_t ring[COMMANDS];
static uint32_t frame, started, baseline, checksum;
static uint32_t encode_ms, submit_ms, batch_encode, batch_submit;

/* Harbor at dusk. Frame index alone drives the sky, surf and beacon. */
static void draw(aster_ge_t *g, uint32_t t)
{
	const uint16_t ink = ASTER_RGB565(16, 24, 50);
	const uint16_t apricot = ASTER_RGB565(255, 165, 107);
	const uint16_t light = ASTER_RGB565(255, 236, 155);
	aster_ge_clear(g, ASTER_RGB565(26, 58, 91));
	aster_ge_grad(g, 0, 0, SIDE, 248, ASTER_RGB565(27, 33, 84), apricot, 0);
	for (uint32_t i = 0; i < 48; i++) {
		uint32_t x = (i * 173 + 37) % 476, y = (i * i * 7 + i * 13) % 104;
		aster_ge_rect(g, 2 + x, 6 + y, 2, 2, (i + t / 4) % 8 ? 0xb59a : light);
	}
	aster_ge_ellipse(g, 164, 183, 58, 58, light, 0);
	for (int i = 0; i < 5; i++)
		aster_ge_rect(g, 106, 190 + 10 * i, 117, 2 + i, apricot);

	for (int i = 0; i < 8; i++) {
		int x = 60 * i, top = 205 + (i * 23) % 40;
		aster_ge_tri(g, x, 247, x + 36, top, x + 36, 247, 0x61d0);
		aster_ge_tri(g, x + 36, 247, x + 36, top, x + 59, 247, 0x310b);
	}
	for (uint32_t i = 0; i < 176; i++) {
		uint32_t phase = (i * 53 + t * 2) % 96;
		uint32_t wave = phase < 48 ? phase : 96 - phase;
		uint32_t y = 249 + i * 13 / 10;
		uint32_t x = i % 2 ? (i * 71 + wave) % 424 : 120 + wave;
		uint16_t color = i % 2 ? 0x3b72 : (i % 6 ? apricot : light);
		aster_ge_rect(g, x, y, 8 + (i * 17) % 48, 1 + i / 80, color);
	}

	aster_ge_tri(g, 271, 373, 367, 338, 457, 373, ink);
	aster_ge_rect(g, 350, 268, 21, 81, 0xff36);
	aster_ge_tri(g, 366, 268, 381, 349, 366, 349, 0xb431);
	aster_ge_rect(g, 350, 292, 20, 14, 0xe248);
	aster_ge_rect(g, 344, 264, 34, 6, ink);
	aster_ge_rect(g, 349, 246, 24, 18, ink);
	aster_ge_ellipse(g, 361, 255, 7, 7, (t % 64 < 16) ? light : apricot, 0);
	aster_ge_tri(g, 342, 246, 361, 231, 380, 246, 0xe248);
}

ASTER_APP_EXPORT int aster_app_init(void)
{
	aster_display_info_t info = {.size = sizeof(info), .version = 1};
	int rc = aster_display_get_info(0, &info, sizeof(info));
	if (rc < 0) return rc;
	if (info.app_width != SIDE || info.app_height != SIDE) return ASTER_ENOTSUP;
	rc = aster_app_set_framerate(FPS);
	if (rc < 0) return rc;
	aster_surface_desc_t desc = {
		.size = sizeof(desc), .version = 1, .width = SIDE, .height = SIDE,
		.format = ASTER_PIXEL_RGB565,
	};
	rc = aster_surface_create(&desc, sizeof(desc), &surface);
	if (rc < 0) return rc;
	aster_ge_init(&painter, surface, SIDE, SIDE, ring, COMMANDS, NULL, 0);
	aster_printf("workload start rgb565=%ux%u cmds=%u warmup=%u frames=%u target_fps=%u\n",
	             SIDE, SIDE, COMMANDS, WARMUP, FRAMES, FPS);
	started = aster_time_now_ms();
	return ASTER_OK;
}

static void fail(const char *step, int rc)
{
	aster_errfmt("workload FAIL step=%s frame=%u rc=%d\n", step, frame, rc);
	aster_app_exit(rc < 0 ? rc : ASTER_EIO);
}

ASTER_APP_EXPORT void aster_app_event(const aster_event_t *event)
{
	if (event->type != ASTER_EVENT_FRAME || !surface) return;
	aster_touch_point_t point;
	int rc = aster_input_touch((uintptr_t)&point, 1);
	if (rc < 0) return fail("touch", rc);

	uint32_t begin = aster_time_now_ms();
	if (begin - started >= LIMIT_MS) return fail("timeout", ASTER_ETIMEDOUT);
	draw(&painter, frame);
	if (painter.n != COMMANDS || painter.submit_calls != frame)
		return fail("batch", painter.n);
	/* Word checksum of the command stream, independent of timing and touch. */
	for (unsigned i = 0; i < COMMANDS; i++)
		for (unsigned j = 0; j < 6; j++)
			checksum = (checksum ^ ring[i].w[j]) * 16777619u;
	uint32_t ready = aster_time_now_ms();
	rc = aster_ge_present(&painter);
	uint32_t end = aster_time_now_ms();
	if (rc != COMMANDS) return fail("present", rc);

	if (++frame <= WARMUP) {
		/* Completion to completion gives N full scheduling intervals for N frames. */
		baseline = end;
		checksum = 2166136261u;
		return;
	}
	encode_ms += ready - begin;
	submit_ms += end - ready;
	uint32_t n = frame - WARMUP;
	if (n % BATCH) return;
	uint32_t elapsed = end - baseline;
	if (!elapsed) return fail("clock", ASTER_ESTATE);
	uint32_t fps100 = (100000u * n + elapsed / 2) / elapsed;
	uint32_t kib_s = n * (SIDE * SIDE * 2 / 1024) * 1000u / elapsed;
	aster_printf("workload batch=%u encode_ms=%u submit_ms=%u frames=%u elapsed_ms=%u fps=%u.%02u rgb_kib_s=%u sum=%08x\n",
	             n / BATCH, encode_ms - batch_encode, submit_ms - batch_submit, n, elapsed,
	             fps100 / 100, fps100 % 100, kib_s, checksum);
	batch_encode = encode_ms;
	batch_submit = submit_ms;
	if (n == FRAMES) {
		aster_printf("workload PASS frames=%u encode_ms=%u submit_ms=%u elapsed_ms=%u fps=%u.%02u rgb_kib_s=%u sum=%08x\n",
		             n, encode_ms, submit_ms, elapsed, fps100 / 100, fps100 % 100, kib_s, checksum);
		aster_app_exit(ASTER_OK);
	}
}

ASTER_APP_EXPORT void aster_app_destroy(void)
{
	if (surface) aster_surface_destroy(surface);
	surface = ASTER_HANDLE_INVALID;
}
