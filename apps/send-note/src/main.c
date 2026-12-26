/* SPDX-License-Identifier: MIT
 * Launch the Notes preview. No storage or app-management permission required.
 */
#include <aster/aster.h>

int aster_app_init(void)
{
    return ASTER_OK;
}

void aster_app_event(const aster_event_t *event)
{
    if (event->type != ASTER_EVENT_FRAME)
        return;
    static const char id[] = "aster.notes";
    static const char note[] = "Hello from Aster";
    int rc = aster_ipc_send(id, sizeof(id) - 1, note, sizeof(note) - 1);
    if (rc < 0) {
        static const char error[] = "Could not open Notes. Check installation and IPC permissions.";
        aster_log(ASTER_LOG_ERROR, error, sizeof(error) - 1);
        aster_app_exit(rc);
    }
    /* A successful call hands off after stop/destroy. No polling is needed. */
}
