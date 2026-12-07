#include "can.h"
#include "drv_can.h"
#include "user_config.h"

uint32_t motor_can_init(uint8_t protocol, uint32_t requested_baud)
{
    uint32_t nominal = requested_baud;
    uint32_t data = 0;
    if (requested_baud > CAN_FD_BAUD_THRESHOLD) {
        nominal = CAN_FD_NOMINAL_BAUD;
        if (protocol == CAN_PROT_CYBERBEAST) {
            data = requested_baud;
        }
    }
    if (!drv_can_init(nominal, data, CAN_TDC)) {
        return 0;
    }
    return data ? data : nominal;
}
