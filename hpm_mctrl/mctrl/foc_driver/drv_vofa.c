#include "drv_vofa.h"

#if VOFA_ENABLE
#include <string.h>

ATTR_PLACE_AT_NONCACHEABLE uint8_t uart_buff[TEST_BUFFER_SIZE] = {0};

volatile bool uart_tx_dma_done;
volatile bool uart_rx_dma_done;

/* Debug counters */
volatile uint32_t dma_isr_count = 0;
volatile uint32_t dma_tc_count = 0;
volatile uint32_t vofa_dropped;

hpm_stat_t uart_tx_trigger_dma(DMA_Type *dma_ptr,
                    uint8_t ch_num,
                    UART_Type *uart_ptr,
                    uint32_t src,
                    uint32_t size)
{
    dma_handshake_config_t config = {0};

    dma_default_handshake_config(dma_ptr, &config);
    config.ch_index = ch_num;
    config.dst = (uint32_t)&uart_ptr->THR;
    config.dst_fixed = true;
    config.src = src;
    config.src_fixed = false;
    config.data_width = DMA_TRANSFER_WIDTH_BYTE;
    config.size_in_byte = size;

    /* CRITICAL: Only mask HALF_TC interrupt, enable TC/ERROR/ABORT interrupts */
    config.interrupt_mask = DMA_INTERRUPT_MASK_HALF_TC;

    return dma_setup_handshake(dma_ptr, &config, true);
}

hpm_stat_t uart_rx_trigger_dma(DMA_Type *dma_ptr,
                    uint8_t ch_num,
                    UART_Type *uart_ptr,
                    uint32_t dst,
                    uint32_t size)
{
    dma_handshake_config_t config = {0};

    dma_default_handshake_config(dma_ptr, &config);
    config.ch_index = ch_num;
    config.dst = dst;
    config.dst_fixed = false;
    config.src = (uint32_t)&uart_ptr->RBR;
    config.src_fixed = true;
    config.data_width = DMA_TRANSFER_WIDTH_BYTE;
    config.size_in_byte = size;
    return dma_setup_handshake(dma_ptr, &config, true);
}


void dma_isr(void)
{
    volatile hpm_stat_t stat_rx_chn = 0, stat_tx_chn = 0;
    stat_rx_chn = dma_check_transfer_status(DEBUG_UART_DMA_CONTROLLER, DEBUG_UART_RX_DMA_CHN);
    if (stat_rx_chn & DMA_CHANNEL_STATUS_TC) {
        uart_rx_dma_done = true;
        /* Clear DMA interrupt flag */
        dma_clear_transfer_status(DEBUG_UART_DMA_CONTROLLER, DEBUG_UART_RX_DMA_CHN);
    }
    stat_tx_chn = dma_check_transfer_status(DEBUG_UART_DMA_CONTROLLER, DEBUG_UART_TX_DMA_CHN);
    if (stat_tx_chn & DMA_CHANNEL_STATUS_TC) {
        uart_tx_dma_done = true;
        /* Clear DMA interrupt flag */
        dma_clear_transfer_status(DEBUG_UART_DMA_CONTROLLER, DEBUG_UART_TX_DMA_CHN);
    }
}
SDK_DECLARE_EXT_ISR_M(DEBUG_UART_DMA_IRQ, dma_isr)

int debug_uart_init(void)
{
    hpm_stat_t stat;
    uart_config_t config = {0};

    board_init_uart(DEBUG_UART);
    uart_default_config(DEBUG_UART, &config);
    clock_add_to_group(BOARD_CONSOLE_UART_CLK_NAME, 0);
    config.baudrate = DEBUG_UART_BAUDRATE;
    config.fifo_enable = true;
    config.dma_enable = true;
    config.src_freq_in_hz = clock_get_frequency(DEBUG_UART_CLK_NAME);
    config.tx_fifo_level = uart_tx_fifo_trg_not_full;
    config.rx_fifo_level = uart_rx_fifo_trg_not_empty;
    stat = uart_init(DEBUG_UART, &config);
    if (stat != status_success) {
        while (1) {
        }
    }

    // intc_m_enable_irq_with_priority(DEBUG_UART_DMA_IRQ, 1);
    dmamux_config(DEBUG_UART_DMAMUX_CONTROLLER, DEBUG_UART_RX_DMAMUX_CHN, DEBUG_UART_RX_DMA_REQ, true);
    dmamux_config(DEBUG_UART_DMAMUX_CONTROLLER, DEBUG_UART_TX_DMAMUX_CHN, DEBUG_UART_TX_DMA_REQ, true);
    return 0;
}

int debug_uart_tx_dma(uint8_t *data, uint32_t size)
{
    int ret = 0;
    hpm_stat_t stat;

    /* 不等待 DMA，也不覆盖还在发送的上一帧。 */
    if (size > sizeof(uart_buff) || dma_channel_is_enable(DEBUG_UART_DMA_CONTROLLER, DEBUG_UART_TX_DMA_CHN)) {
        return -1;
    }
    /* Reset DMA done flag before starting new transfer */
    uart_tx_dma_done = false;

    memcpy(uart_buff, data, size);
    __asm volatile ("fence iorw,iorw" ::: "memory");
    /* config tx dma transfer */
    stat = uart_tx_trigger_dma(DEBUG_UART_DMA_CONTROLLER,
                               DEBUG_UART_TX_DMA_CHN,
                               DEBUG_UART,
                               core_local_mem_to_sys_address(BOARD_RUNNING_CORE, (uint32_t)uart_buff),
                               size);
    if (stat != status_success)
    {
        ret = -1;

        goto __exit;
    }

    /* DMA completes asynchronously. */

__exit:
    return ret;
}
stc_printdata_t stcPrinrdata;
uint8_t msg[16];

int debug_init(void)
{
    int ret = 0;
    stcPrinrdata.printdatacnt = 0;
    debug_uart_init();
    return ret;
}

void printdata(float data1,float data2,float data3)
{
    if(++stcPrinrdata.printdatacnt > PRINTCNT)
    {
        stcPrinrdata.printdatacnt = 0;
        
        stcPrinrdata.data1.floatdata = data1;
        stcPrinrdata.data2.floatdata = data2;
        stcPrinrdata.data3.floatdata = data3;
        stcPrinrdata.data4.uintdata = 0x0000807f;

        msg[0] = stcPrinrdata.data1.uintdata;
        msg[1] = stcPrinrdata.data1.uintdata >> 8;
        msg[2] = stcPrinrdata.data1.uintdata >> 16;
        msg[3] = stcPrinrdata.data1.uintdata >> 24;

        msg[4] = stcPrinrdata.data2.uintdata;
        msg[5] = stcPrinrdata.data2.uintdata >> 8;
        msg[6] = stcPrinrdata.data2.uintdata >> 16;
        msg[7] = stcPrinrdata.data2.uintdata >> 24;

        msg[8] = stcPrinrdata.data3.uintdata;
        msg[9] = stcPrinrdata.data3.uintdata >> 8;
        msg[10] = stcPrinrdata.data3.uintdata >> 16;
        msg[11] = stcPrinrdata.data3.uintdata >> 24;

        msg[12] = stcPrinrdata.data4.uintdata >> 24;
        msg[13] = stcPrinrdata.data4.uintdata >> 16;
        msg[14] = stcPrinrdata.data4.uintdata >> 8;
        msg[15] = stcPrinrdata.data4.uintdata;
        if (debug_uart_tx_dma(msg, sizeof(msg)) != 0) vofa_dropped++;
    }
}
#endif /* VOFA_ENABLE */
