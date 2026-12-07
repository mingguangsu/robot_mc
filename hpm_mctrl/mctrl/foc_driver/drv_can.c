#include "drv_can.h"
#include "can_transport.h"
#include "motor_io.h"

#include "board.h"
#include "hpm_mcan_drv.h"
#include <string.h>

static bool can_ready;
static bool fd_enabled;

#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && MCAN_SOC_MSG_BUF_IN_AHB_RAM
ATTR_PLACE_AT(".ahb_sram")
static uint32_t message_ram[MCAN_MSG_BUF_SIZE_IN_WORDS];
#endif

bool drv_can_init(uint32_t nominal_baud, uint32_t data_baud, int tdc)
{
    MCAN_Type *base = BOARD_APP_CAN_BASE;
    mcan_config_t config;

    can_ready = false;
    board_init_can(base);
    board_can_transceiver_phy_set(base, false);
    uint32_t clock_hz = board_init_can_clock(base);
    /* The SDK divides the clock by the bitrate using integer arithmetic. */
    if (nominal_baud == 0 || clock_hz == 0 || clock_hz % nominal_baud != 0 ||
        (data_baud != 0 && clock_hz % data_baud != 0)) {
        return false;
    }
#if defined(MCAN_SOC_MSG_BUF_IN_AHB_RAM) && MCAN_SOC_MSG_BUF_IN_AHB_RAM
    const mcan_msg_buf_attr_t ram = { (uint32_t)message_ram, sizeof(message_ram) };
    if (mcan_set_msg_buf_attr(base, &ram) != status_success) {
        return false;
    }
#endif
    mcan_get_default_config(base, &config);
    config.baudrate = nominal_baud;
    config.enable_canfd = data_baud != 0;
    if (config.enable_canfd) {
        config.baudrate_fd = data_baud;
        config.enable_tdc = tdc != 0;
        config.tdc_config.ssp_offset = tdc > 0 ? tdc : 0;
        mcan_get_default_ram_config(base, &config.ram_config, true);
    }
    /* The SDK routes both identifier formats to FIFO0. The PWM ISR polls
     * it and dispatches at most two frames per tick. */
    if (mcan_init(base, &config, clock_hz) != status_success) {
        return false;
    }
    board_can_transceiver_phy_set(base, true);
    fd_enabled = config.enable_canfd;
    can_ready = true;
    return true;
}

bool can_rx_fetch(can_frame_t *frame)
{
    mcan_rx_message_t rx;
    if (!can_ready || frame == NULL ||
        mcan_read_rxfifo(BOARD_APP_CAN_BASE, 0, &rx) != status_success) {
        return false;
    }
    frame->id_type = rx.use_ext_id ? CAN_EXTENDED_ID : CAN_STANDARD_ID;
    frame->id = rx.use_ext_id ? rx.ext_id : rx.std_id;
    frame->is_remote = rx.rtr;
    frame->is_fd = rx.canfd_frame;
    frame->is_brs = rx.bitrate_switch;
    frame->len = (!rx.canfd_frame && rx.dlc > 8) ? 8 : mcan_get_message_size_from_dlc(rx.dlc);
    if (!rx.rtr) {
        memcpy(frame->data, rx.data_8, frame->len);
    } else {
        memset(frame->data, 0, frame->len);
    }
    return true;
}

bool can_send_frame_ex(uint32_t id, uint32_t id_type, bool remote, bool fd, bool brs,
                       const uint8_t *data, uint8_t len)
{
    if (!can_ready || id_type > CAN_EXTENDED_ID ||
        id > (id_type == CAN_STANDARD_ID ? 0x7ffu : 0x1fffffffu) ||
        len > (fd ? CAN_MAX_FRAME_BYTES : 8) || (fd && (!fd_enabled || remote)) ||
        (brs && !fd) || (!remote && len && data == NULL)) {
        return false;
    }
    mcan_tx_frame_t tx = {0};
    tx.use_ext_id = id_type == CAN_EXTENDED_ID;
    if (tx.use_ext_id) {
        tx.ext_id = id;
    } else {
        tx.std_id = id;
    }
    tx.rtr = remote;
    tx.canfd_frame = fd;
    tx.bitrate_switch = brs;
    uint8_t dlc = len <= 8 ? len : 9;
    while (mcan_get_message_size_from_dlc(dlc) < len) {
        ++dlc;
    }
    tx.dlc = dlc;
    if (!remote && len) {
        memcpy(tx.data_8, data, len);  /* unused FD padding stays zero */
    }
    /* Main-loop replies and control-ISR replies share the TX put index. */
    unsigned irq = motor_irq_save();
    hpm_stat_t status = mcan_transmit_via_txfifo_nonblocking(BOARD_APP_CAN_BASE, &tx, NULL);
    motor_irq_restore(irq);
    return status == status_success;
}

uint8_t motor_can_tec(void)
{
    return can_ready ? MCAN_ECR_TEC_GET(BOARD_APP_CAN_BASE->ECR) : 0;
}

uint8_t motor_can_rec(void)
{
    return can_ready ? MCAN_ECR_REC_GET(BOARD_APP_CAN_BASE->ECR) : 0;
}

uint8_t motor_can_lec(void)
{
    return can_ready ? mcan_get_last_error_code(BOARD_APP_CAN_BASE) : 0;
}
