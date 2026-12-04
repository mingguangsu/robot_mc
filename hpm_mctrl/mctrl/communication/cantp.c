#include "cantp.h"
#include <string.h>

#include "osal_event.h"
#include "can.h"

static volatile bool has_new_rcv_msg;
static volatile bool has_sent_out;
static volatile bool has_error;
static volatile bool tx_event_occurred;
static volatile bool timeout_event_occurred;
static volatile bool rxfifo0_event_occurred;
static volatile bool rxfifo1_event_occurred;
static volatile mcan_rx_message_t s_can_rx_buf;
static volatile mcan_tx_event_fifo_elem_t s_can_tx_evt;

#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
#if defined(HPM_MCAN0)
ATTR_PLACE_AT(".ahb_sram")
uint32_t mcan0_msg_buf[MCAN_MSG_BUF_SIZE_IN_WORDS];
#endif
#if defined(HPM_MCAN1)
ATTR_PLACE_AT(".ahb_sram")
uint32_t mcan1_msg_buf[MCAN_MSG_BUF_SIZE_IN_WORDS];
#endif
#if defined(HPM_MCAN2)
ATTR_PLACE_AT(".ahb_sram")
uint32_t mcan2_msg_buf[MCAN_MSG_BUF_SIZE_IN_WORDS];
#endif
#if defined(HPM_MCAN3)
ATTR_PLACE_AT(".ahb_sram")
uint32_t mcan3_msg_buf[MCAN_MSG_BUF_SIZE_IN_WORDS];
#endif
#if defined(HPM_MCAN4)
ATTR_PLACE_AT(".ahb_sram")
uint32_t mcan4_msg_buf[MCAN_MSG_BUF_SIZE_IN_WORDS];
#endif
#if defined(HPM_MCAN5)
ATTR_PLACE_AT(".ahb_sram")
uint32_t mcan5_msg_buf[MCAN_MSG_BUF_SIZE_IN_WORDS];
#endif
#if defined(HPM_MCAN6)
ATTR_PLACE_AT(".ahb_sram")
uint32_t mcan6_msg_buf[MCAN_MSG_BUF_SIZE_IN_WORDS];
#endif
#if defined(HPM_MCAN7)
ATTR_PLACE_AT(".ahb_sram")
uint32_t mcan7_msg_buf[MCAN_MSG_BUF_SIZE_IN_WORDS];
#endif
#endif

static can_info_t s_can_info[] = {
#if defined(HPM_MCAN0)
    {
        .can_base = HPM_MCAN0,
        .irq_num = IRQn_MCAN0,
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
        .ram_base = (uint32_t)&mcan0_msg_buf,
        .ram_size = sizeof(mcan0_msg_buf),
#endif
    },
#endif
#if defined(HPM_MCAN1)
    {
        .can_base = HPM_MCAN1,
        .irq_num = IRQn_MCAN1,
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
        .ram_base = (uint32_t)&mcan1_msg_buf,
        .ram_size = sizeof(mcan1_msg_buf),
#endif
    },
#endif
#if defined(HPM_MCAN2)
    {
        .can_base = HPM_MCAN2,
        .irq_num = IRQn_MCAN2,
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
        .ram_base = (uint32_t)&mcan2_msg_buf,
        .ram_size = sizeof(mcan2_msg_buf),
#endif
    },
#endif
#if defined(HPM_MCAN3)
    {
        .can_base = HPM_MCAN3,
        .irq_num = IRQn_MCAN3,
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
        .ram_base = (uint32_t)&mcan3_msg_buf,
        .ram_size = sizeof(mcan3_msg_buf),
#endif
    },
#endif
#if defined(HPM_MCAN4)
    {
        .can_base = HPM_MCAN4,
        .irq_num = IRQn_MCAN4,
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
        .ram_base = (uint32_t)&mcan4_msg_buf,
        .ram_size = sizeof(mcan4_msg_buf),
#endif
    },
#endif
#if defined(HPM_MCAN5)
    {
        .can_base = HPM_MCAN5,
        .irq_num = IRQn_MCAN5,
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
        .ram_base = (uint32_t)&mcan5_msg_buf,
        .ram_size = sizeof(mcan5_msg_buf),
#endif
    },
#endif
#if defined(HPM_MCAN6)
    {
        .can_base = HPM_MCAN6,
        .irq_num = IRQn_MCAN6,
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
        .ram_base = (uint32_t)&mcan6_msg_buf,
        .ram_size = sizeof(mcan6_msg_buf),
#endif
    },
#endif
#if defined(HPM_MCAN7)
    {
        .can_base = HPM_MCAN7,
        .irq_num = IRQn_MCAN7,
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
        .ram_base = (uint32_t)&mcan7_msg_buf,
        .ram_size = sizeof(mcan7_msg_buf),
#endif
    },
#endif
};

SDK_DECLARE_EXT_ISR_M(BOARD_APP_CAN_IRQn, board_can_isr)
void board_can_isr(void)
{
    MCAN_Type *base = BOARD_APP_CAN_BASE;
    uint32_t flags = mcan_get_interrupt_flags(base);
    /* New message is available in RXFIFO0 */
    if ((flags & MCAN_INT_RXFIFO0_NEW_MSG) != 0)
    {
        // mcan_read_rxfifo(base, 0, (mcan_rx_message_t *)&s_can_rx_buf);
        has_new_rcv_msg = true;
        rxfifo0_event_occurred = true;
        osal_set_event(CanRecvTaskID, CAN_RECV_FIFO0_EVT);
    }
    /* New message is available in RXFIFO1 */
    if ((flags & MCAN_INT_RXFIFO1_NEW_MSG) != 0U)
    {
        mcan_read_rxfifo(base, 1, (mcan_rx_message_t *)&s_can_rx_buf);
        has_new_rcv_msg = true;
        rxfifo1_event_occurred = true;
    }
    /* New message is available in RXBUF */
    if ((flags & MCAN_INT_MSG_STORE_TO_RXBUF) != 0U)
    {
        has_new_rcv_msg = true;
        /* NOTE: Below code is for demonstration purpose, the performance is not optimized
         *       Users should optimize the performance according to real use case.
         */
        for (uint32_t buf_index = 0; buf_index < MCAN_RXBUF_SIZE_CAN_DEFAULT; buf_index++)
        {
            if (mcan_is_rxbuf_data_available(base, buf_index))
            {
                mcan_read_rxbuf(base, buf_index, (mcan_rx_message_t *)&s_can_rx_buf);
                mcan_clear_rxbuf_data_available_flag(base, buf_index);
            }
        }
    }
    /* New TX Event occurred */
    if ((flags & MCAN_INT_TX_EVT_FIFO_NEW_ENTRY) != 0)
    {
        mcan_read_tx_evt_fifo(BOARD_APP_CAN_BASE, (mcan_tx_event_fifo_elem_t *)&s_can_tx_evt);
        tx_event_occurred = true;
    }
    /* Transmit completed */
    if ((flags & MCAN_EVENT_TRANSMIT) != 0U)
    {
        has_sent_out = true;
    }
    /* Error happened */
    if ((flags & MCAN_EVENT_ERROR) != 0)
    {
        has_error = true;
    }

    if ((flags & MCAN_INT_TIMEOUT_OCCURRED) != 0)
    {
        timeout_event_occurred = true;
    }
    mcan_clear_interrupt_flags(BOARD_APP_CAN_BASE, flags);
}

void show_received_can_message(const mcan_rx_message_t *rx_msg)
{
    uint32_t msg_len = mcan_get_message_size_from_dlc(rx_msg->dlc);
    if (rx_msg->use_ext_id)
    {
        printf("CAN message info:\nID=%08x\nContent=:\n", rx_msg->ext_id);
    }
    else
    {
        printf("CAN message info:\nID=%08x\nContent=:\n", rx_msg->std_id);
    }
    uint32_t remaining_size = msg_len;
    uint32_t print_size;

    for (uint32_t i = 0; i < msg_len; i += 16)
    {
        print_size = MIN(remaining_size, 16);
        for (uint32_t j = 0; j < print_size; j++)
        {
            printf("%02x ", rx_msg->data_8[i + j]);
        }
        printf("\n");
        remaining_size -= print_size;
    }
}

#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
static can_info_t *find_board_can_info(void)
{
    MCAN_Type *base = BOARD_APP_CAN_BASE;

    for (uint32_t i = 0; i < ARRAY_SIZE(s_can_info); i++)
    {
        if (s_can_info[i].can_base == base)
        {
            return &s_can_info[i];
        }
    }
    return NULL;
}
#endif

static int mcan0_configuration(void)
{
    MCAN_Type *base = BOARD_APP_CAN_BASE;
    mcan_config_t can_config = {0};
    hpm_stat_t status = 0;
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
    can_info_t *can_info = find_board_can_info();
    assert(can_info != NULL);
    mcan_msg_buf_attr_t attr = {can_info->ram_base, can_info->ram_size};
    status = mcan_set_msg_buf_attr(can_info->can_base, &attr);
    if (status != status_success)
    {
        return -1;
    }
#endif
    mcan_get_default_config(base, &can_config);
    // can_config.baudrate = 500000; /* 500kbps */
    can_config.mode = mcan_mode_normal;

    can_config.enable_canfd = true;
    mcan_get_default_ram_config(base, &can_config.ram_config, true);
    can_config.baudrate = 500000;     // 仲裁段 500kbps
    can_config.baudrate_fd = 2000000; // 数据段 2Mbps
    can_config.can20_samplepoint_min = 750;
    can_config.can20_samplepoint_max = 875;
    can_config.canfd_samplepoint_min = 700;
    can_config.canfd_samplepoint_max = 800;
    board_init_can(base);
    uint32_t can_src_clk_freq = board_init_can_clock(base);
    uint32_t interrupt_mask = MCAN_EVENT_RECEIVE | MCAN_EVENT_TRANSMIT;
    status = mcan_init(base, &can_config, can_src_clk_freq);
    if (status != status_success)
    {
        return -2;
    }
    mcan_enable_interrupts(base, interrupt_mask);
    mcan_enable_txbuf_transmission_interrupt(base, ~0UL);

    intc_m_enable_irq_with_priority(BOARD_APP_CAN_IRQn, 1);
    return 0;
}

int cantp_init(void)
{
    board_can_transceiver_phy_set(BOARD_APP_CAN_BASE, true);
    /* Initialize CAN */
    for (uint32_t i = 0; i < ARRAY_SIZE(s_can_info); i++)
    {
        can_info_t *info = &s_can_info[i];
        board_init_can(info->can_base);
        info->clock_freq = board_init_can_clock(info->can_base);
    }

    /* For the device with the MCAN message buffer located in the AHB RAM, the software must:
     *      1. place the message buffer at the AHB RAM
     *      2. set the message buffer attribute before initializing the MCAN peripheral
     */
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && (MCAN_SOC_MSG_BUF_IN_AHB_RAM == 1)
    MCAN_Type *base = BOARD_APP_CAN_BASE;
    can_info_t *can_info = find_board_can_info();
    mcan_msg_buf_attr_t attr = {can_info->ram_base, can_info->ram_size};
    hpm_stat_t status = mcan_set_msg_buf_attr(base, &attr);
    if (status != status_success)
    {
        printf("Error was detected during setting message buffer attribute, please check the arguments\n");
        return status;
    }
#endif
    mcan0_configuration();
    return 0;
}

void board_can_loopback_test_in_interrupt_mode(void)
{
    MCAN_Type *base = BOARD_APP_CAN_BASE;
    mcan_tx_frame_t tx_buf;
    memset(&tx_buf, 0, sizeof(tx_buf));
    tx_buf.dlc = 8;

    for (uint32_t i = 0; i < 64; i++)
    {
        tx_buf.data_8[i] = (uint8_t)i | (i << 4);
    }
    tx_buf.std_id = 0x103;
    mcan_transmit_via_txfifo_nonblocking(base, &tx_buf, NULL);

    mcan_tx_frame_t tx_buf1;
    memset(&tx_buf1, 0, sizeof(tx_buf1));
    tx_buf1.dlc = 8;

    for (uint32_t i = 0; i < 64; i++)
    {
        tx_buf1.data_8[i] = (uint8_t)i | (i << 2);
    }
    tx_buf1.std_id = 0x104;
    mcan_transmit_via_txfifo_nonblocking(base, &tx_buf1, NULL);
}

static uint8_t CanTpGetDlcFromLen(uint8_t len)
{
    if (len <= 8U) {
        return len;
    }
    if (len <= 12U) {
        return MCAN_MSG_DLC_12_BYTES;
    }
    if (len <= 16U) {
        return MCAN_MSG_DLC_16_BYTES;
    }
    if (len <= 20U) {
        return MCAN_MSG_DLC_20_BYTES;
    }
    if (len <= 24U) {
        return MCAN_MSG_DLC_24_BYTES;
    }
    if (len <= 32U) {
        return MCAN_MSG_DLC_32_BYTES;
    }
    if (len <= 48U) {
        return MCAN_MSG_DLC_48_BYTES;
    }
    return MCAN_MSG_DLC_64_BYTES;
}

void CanTpSend(MCAN_Type *base, uint32_t id, uint8_t *buf, uint8_t len)
{
    mcan_tx_frame_t tx_buf = {0};
    uint32_t msg_len;

    if ((base == NULL) || (buf == NULL) || (len == 0U) || (len > 64U)) {
        return;
    }

    tx_buf.std_id = id;
    tx_buf.dlc = CanTpGetDlcFromLen(len);
    tx_buf.canfd_frame = 1;
    tx_buf.bitrate_switch = 1;

    msg_len = mcan_get_message_size_from_dlc(tx_buf.dlc);
    if (msg_len > sizeof(tx_buf.data_8)) {
        return;
    }
    memcpy(tx_buf.data_8, buf, len);
    mcan_transmit_via_txfifo_nonblocking(base, &tx_buf, NULL);
}





