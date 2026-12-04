#ifndef __CANTP_H__
#define __CANTP_H__

#ifdef __cplusplus
extern "C" {
#endif

#include "hpm_mcan_drv.h"
#include "board.h"
#include <stdint.h>
#include <stdio.h>
#include <assert.h>

typedef struct {
    MCAN_Type *can_base;
    uint32_t clock_freq;
    uint32_t irq_num;
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
    uint32_t ram_base;
    uint32_t ram_size;
#endif
} can_info_t;

int cantp_init(void);
void board_can_loopback_test_in_interrupt_mode(void);
void CanTpSend(MCAN_Type *base, uint32_t id, uint8_t *buf, uint8_t len);
#ifdef __cplusplus
}
#endif
#endif /* __CANTP_H__ */
