#include "can_transport.h"

/* Replace these weak operations when the board CAN driver is supplied. */
__attribute__((weak)) uint32_t motor_can_init(uint8_t protocol, uint32_t baud)
{ (void)protocol; (void)baud; return 0; }
__attribute__((weak)) bool can_rx_fetch(can_frame_t *frame)
{ (void)frame; return false; }
__attribute__((weak)) bool can_send_frame_ex(uint32_t id, uint32_t type, bool remote,
    bool fd, bool brs, const uint8_t *data, uint8_t len)
{
    (void)id; (void)type; (void)remote; (void)fd; (void)brs; (void)data; (void)len;
    return false;
}
__attribute__((weak)) uint8_t motor_can_tec(void){return 0;}
__attribute__((weak)) uint8_t motor_can_rec(void){return 0;}
__attribute__((weak)) uint8_t motor_can_lec(void){return 0;}
