/* SPDX-License-Identifier: MIT
 * Compile this unmodified with each SDK under test. Measure on the same
 * device. Every call crosses the guest boundary, with no UART in the loop.
 */
#include <aster/aster.h>
#include "aster_printf.h"

enum { CALLS = 100000, ROUNDS = 8 };
static volatile uint32_t sink;

int32_t aster_app_init(void)
{
    return aster_app_set_framerate(60);
}

void aster_app_event(const aster_event_t *event)
{
    static uint32_t index;
    if (event->type != ASTER_EVENT_FRAME)
        return;

    uint32_t kind = index % 3, sum = 0;
    uint32_t start = aster_time_now_ms();
    switch (kind) {
    case 0:
        for (unsigned i = 0; i < CALLS; i++)
            sum += aster_time_now_ms();
        break;
    case 1:
        for (unsigned i = 0; i < CALLS; i++)
            sum += aster_system_get_abi_version();
        break;
    default:
        for (unsigned i = 0; i < CALLS; i++)
            sum += aster_system_has_feature(ASTER_FEATURE_DISPLAY);
        break;
    }
    uint32_t elapsed = aster_time_now_ms() - start;
    sink = sum;
    char buf[112];
    int n = aster_snprintf(buf, sizeof(buf), "ABIBENCH round=%u kind=%u calls=%u ms=%u\n",
                           index / 3, kind, (unsigned)CALLS, elapsed);
    if (n > 0 && (unsigned)n < sizeof(buf))
        aster_log(ASTER_LOG_INFO, buf, (unsigned)n);
    if (++index == ROUNDS * 3)
        aster_app_exit(0);
}
