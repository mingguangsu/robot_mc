#ifndef DRV_VOFA_H
#define DRV_VOFA_H
/* 0: 原 UART0 控制台和 HqMc，1: UART0 只发 VOFA+，控制走 PCAN。 */
#ifndef VOFA_ENABLE
#define VOFA_ENABLE 1
#endif

#if VOFA_ENABLE
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#include "board.h"
#include "hpm_clock_drv.h"
#include "hpm_uart_drv.h"
#ifdef HPMSOC_HAS_HPMSDK_DMAV2
#include "hpm_dmav2_drv.h"
#else
#include "hpm_dma_drv.h"
#endif
#include "hpm_dmamux_drv.h"
#include "hpm_l1c_drv.h"
#include "hpm_common.h"

#define DEBUG_UART                   BOARD_CONSOLE_UART_BASE
#define DEBUG_UART_CLK_NAME          BOARD_CONSOLE_UART_CLK_NAME
#define DEBUG_UART_TX_DMA_REQ        BOARD_CONSOLE_UART_TX_DMA_REQ
#define DEBUG_UART_RX_DMA_REQ        BOARD_CONSOLE_UART_RX_DMA_REQ

#define DEBUG_UART_DMA_CONTROLLER    BOARD_APP_HDMA
#define DEBUG_UART_DMAMUX_CONTROLLER BOARD_APP_DMAMUX
#define DEBUG_UART_TX_DMA_CHN        (0U)
#define DEBUG_UART_RX_DMA_CHN        (1U)
#define DEBUG_UART_TX_DMAMUX_CHN     DMA_SOC_CHN_TO_DMAMUX_CHN(DEBUG_UART_DMA_CONTROLLER, DEBUG_UART_TX_DMA_CHN)
#define DEBUG_UART_RX_DMAMUX_CHN     DMA_SOC_CHN_TO_DMAMUX_CHN(DEBUG_UART_DMA_CONTROLLER, DEBUG_UART_RX_DMA_CHN)
#define DEBUG_UART_DMA_IRQ           BOARD_APP_HDMA_IRQ

#define TEST_BUFFER_SIZE            (16U)

#define DEBUG_UART_BAUDRATE         (2000000UL)
#define PRINTCNT                    (1U)  /* 每 PRINTCNT + 1 拍发送，20 kHz / 2 = 10 kHz */

typedef union {
    float floatdata;
    uint32_t uintdata;
} f32data;

typedef struct {
    f32data data1, data2, data3, data4;
    uint8_t printdatacnt;
} stc_printdata_t;

int debug_init(void);
void printdata(float data1, float data2, float data3);

int debug_uart_init(void);
int debug_uart_tx_dma(uint8_t *data, uint32_t size);

#ifdef __cplusplus
}
#endif
#endif /* VOFA_ENABLE */
#endif /* DRV_VOFA_H */
