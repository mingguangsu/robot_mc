
#include "hpm_spi_drv.h"
#ifdef HPMSOC_HAS_HPMSDK_DMAV2
#include "hpm_dmav2_drv.h"
#else
#include "hpm_dma_drv.h"
#endif
#include "hpm_dmamux_drv.h"
#include "hpm_trgm_drv.h"
#include "board.h"

#include "drv_spi.h"


#define MT_SPI                          HPM_SPI0
#define MT_SPI_SCLK_FREQ                (16000000UL)
#define MT_SPI_DMA                      BOARD_APP_HDMA
#define MT6835_READ_CMD                 (0xA0U) /* Burst read, command + address = 0xA003 */
#define MT6835_ANGLE_ADDR               (0x03U)
#define MT_SPI_RX_DMA_REQ               HPM_DMA_SRC_SPI0_RX
#define MT_SPI_TX_DMA_REQ               HPM_DMA_SRC_SPI0_TX
#define MT_SPI_RX_DMA_CH                3
#define MT_SPI_TX_DMA_CH                2
#define MT_SPI_RX_DMAMUX_CH             DMA_SOC_CHN_TO_DMAMUX_CHN(MT_SPI_DMA, MT_SPI_RX_DMA_CH)
#define MT_SPI_TX_DMAMUX_CH             DMA_SOC_CHN_TO_DMAMUX_CHN(MT_SPI_DMA, MT_SPI_TX_DMA_CH)


/* data width definition */
#define MT_SPI_DATA_LEN_IN_BIT          (32U) /* ANGLE[20:0], STATUS[2:0], CRC[7:0] */
#define MT_SPI_DMA_TRANS_DATA_WIDTH     DMA_TRANSFER_WIDTH_WORD


#define SPI_TEST_DMA_TX_CH              (2U)
#define SPI_TEST_DMA_RX_CH              (3U)
#define SPI1_TX_DMA_CH                  (4U)
#define SPI1_RX_DMA_CH                  (5U)
#define SPI1_TX_DMAMUX_CH               DMA_SOC_CHN_TO_DMAMUX_CHN(MT_SPI_DMA, SPI1_TX_DMA_CH)
#define SPI1_RX_DMAMUX_CH               DMA_SOC_CHN_TO_DMAMUX_CHN(MT_SPI_DMA, SPI1_RX_DMA_CH)

ATTR_PLACE_AT(".fast_ram")              volatile uint32_t enc_spi_buff[16];
ATTR_PLACE_AT(".fast_ram")              uint32_t spi_cmddata;
// 


#include "hpm_pwmv2_drv.h"
_Static_assert((unsigned)MT6835_AUTOCAL_RANGE <= 7U, "Invalid MT6835 calibration range");
_Static_assert((unsigned)MT6835_BANDWIDTH <= 7U, "Invalid MT6835 bandwidth");
volatile int mt6835_autocal_readback = -1;
volatile int mt6835_bandwidth_readback = -1;

static hpm_stat_t mt6835_reg_transfer(SPI_Type *ptr, uint8_t reg_addr, bool write, uint8_t *value)
{
    spi_control_config_t ctrl = {0};
    uint8_t cmd = write ? 0x60U : 0x30U;
    uint32_t addr = reg_addr;
    spi_master_get_default_control_config(&ctrl);
    ctrl.master_config.cmd_enable = true;
    ctrl.master_config.addr_enable = true;
    ctrl.common_config.trans_mode = write ? spi_trans_write_only : spi_trans_read_only;
    board_delay_us(2);
    return spi_transfer(ptr, &ctrl, &cmd, &addr, write ? value : NULL, write ? 1U : 0U,
                        write ? NULL : value, write ? 0U : 1U);
}

/* Preserve factory bits and verify the whole register before starting DMA. */
static int mt6835_configure_field(SPI_Type *ptr, uint8_t addr, uint8_t mask,
                                  unsigned shift, uint8_t value)
{
    uint8_t reg, check;
    if (mt6835_reg_transfer(ptr, addr, false, &reg) != status_success) return -2;

    uint8_t target = (uint8_t)((reg & ~mask) | ((value << shift) & mask));
    if (reg != target && mt6835_reg_transfer(ptr, addr, true, &target) != status_success) return -2;
    if (mt6835_reg_transfer(ptr, addr, false, &check) != status_success) return -2;
    return check == target ? (int)((check & mask) >> shift) : -3;
}

int spi_dma_read_init(SPI_Type *ptr)
{
    spi_timing_config_t timing_config = {0};
    spi_format_config_t format_config = {0};
    spi_control_config_t control_config = {0};
    hpm_stat_t stat;
    const clock_name_t spi_clock = (ptr == HPM_SPI0) ? clock_spi0 : clock_spi1;
    uint32_t spi_tx_trans_count, spi_rx_trans_count;
    uint32_t init_addr = MT6835_ANGLE_ADDR;
    
    for (int i = 0; i < 16; i++)
    {
        enc_spi_buff[i] = 0;
    } 
    /* Only change the encoder SPI clock nodes. PLL1_CLK0 / 5 = 160 MHz,
     * then the SPI master divides by 10 for a 16 MHz SCLK. */
    (void)board_init_spi_clock(ptr);
    stat = clock_set_source_divider(spi_clock, clk_src_pll1_clk0, 5U);
    DRV_SPI_ASSERT(stat == status_success);
    const uint32_t spi_src_hz = clock_get_frequency(spi_clock);
    DRV_SPI_ASSERT(spi_src_hz == 160000000UL);
    
    /* set SPI sclk frequency for master */
    spi_master_get_default_timing_config(&timing_config);
    timing_config.master_config.cs2sclk = spi_cs2sclk_half_sclk_4;
    timing_config.master_config.clk_src_freq_in_hz = spi_src_hz;
    timing_config.master_config.sclk_freq_in_hz = MT_SPI_SCLK_FREQ;
    if (status_success != spi_master_timing_init(ptr, &timing_config))
    {
        DRV_SPI_ASSERT(0);
    }

    /* set SPI format config for master */
    spi_master_get_default_format_config(&format_config);
    format_config.master_config.addr_len_in_bytes = 1U;
    format_config.common_config.data_len_in_bits = MT_SPI_DATA_LEN_IN_BIT;
    format_config.common_config.data_merge = false;
    format_config.common_config.mosi_bidir = false;
    format_config.common_config.lsb = false;
    format_config.common_config.mode = spi_master_mode;
    format_config.common_config.cpol = spi_sclk_high_idle;
    format_config.common_config.cpha = spi_sclk_sampling_even_clk_edges;
    if (ptr == HPM_SPI0) {
        format_config.common_config.data_len_in_bits = 8U;
        spi_format_init(ptr, &format_config);
        board_delay_ms(3);
        mt6835_autocal_readback = mt6835_configure_field(ptr, MT6835_REG_AUTOCAL,
                                                        MT6835_FREQ_MASK, 4U, MT6835_AUTOCAL_RANGE);
        mt6835_bandwidth_readback = mt6835_configure_field(ptr, MT6835_REG_BANDWIDTH,
                                                          MT6835_BW_MASK, 0U, MT6835_BANDWIDTH);
        format_config.common_config.data_len_in_bits = MT_SPI_DATA_LEN_IN_BIT;
    }
    spi_format_init(ptr, &format_config);

    /* set SPI control config for master */
    spi_master_get_default_control_config(&control_config);
    control_config.master_config.cmd_enable = true;      // 开启硬件自动发送CMD
    control_config.master_config.addr_enable = true;     // 开启硬件自动发送ADDR
    control_config.master_config.addr_phase_fmt = spi_address_phase_format_single_io_mode;
    control_config.common_config.tx_dma_enable = false;
    control_config.common_config.rx_dma_enable = true;
    control_config.common_config.trans_mode = spi_trans_read_only;
    control_config.common_config.data_phase_fmt = spi_single_io_mode;
    control_config.common_config.dummy_cnt = spi_dummy_count_1;
    control_config.common_config.cs_index = spi_cs_0;
    spi_tx_trans_count = 0;
    spi_rx_trans_count = 1;
    stat = spi_control_init(ptr, &control_config, spi_tx_trans_count, spi_rx_trans_count);
    if (stat == status_success) {
        stat = spi_write_address(ptr, spi_master_mode, &control_config, &init_addr);
    }
    if (stat == status_success) {
        spi_enable_dma(ptr, spi_rx_dma_enable);
    }
    if (stat != status_success)
    {
        DRV_SPI_ASSERT(0);
    }

    return 0;
}

void dma_transfer_SPI_config(SPI_Type *ptr)
{
    uint8_t dma_tx_ch = 0;
    uint8_t dma_rx_ch = 0;
    dma_channel_config_t ch_config = {0};

    if (ptr == HPM_SPI0)
        dma_disable_channel(BOARD_APP_HDMA, SPI_TEST_DMA_TX_CH);
    else
        dma_disable_channel(BOARD_APP_HDMA, SPI1_TX_DMA_CH);
    if (ptr == HPM_SPI0)
        dma_disable_channel(BOARD_APP_HDMA, SPI_TEST_DMA_RX_CH);
    else
        dma_disable_channel(BOARD_APP_HDMA, SPI1_RX_DMA_CH);
    // dma_reset(BOARD_APP_HDMA);  // 注释掉，避免清除串口DMA配置
    spi_cmddata = MT6835_READ_CMD;

    dma_default_channel_config(BOARD_APP_HDMA, &ch_config);
    ch_config.src_addr = core_local_mem_to_sys_address(HPM_CORE0, (uint32_t)&spi_cmddata);
    ch_config.dst_addr = (uint32_t)&ptr->CMD;
    ch_config.src_mode = DMA_HANDSHAKE_MODE_HANDSHAKE;
    ch_config.src_width = DMA_TRANSFER_WIDTH_WORD;
    ch_config.src_addr_ctrl = DMA_ADDRESS_CONTROL_FIXED;
    ch_config.src_burst_size = DMA_NUM_TRANSFER_PER_BURST_1T;
    ch_config.dst_width = DMA_TRANSFER_WIDTH_WORD;
    ch_config.dst_addr_ctrl = DMA_ADDRESS_CONTROL_FIXED;
    ch_config.dst_mode = DMA_HANDSHAKE_MODE_NORMAL;
    ch_config.size_in_byte = 4;
    ch_config.en_infiniteloop = true;

    if (ptr == HPM_SPI0)
    {
        dma_tx_ch = SPI_TEST_DMA_TX_CH;
        dma_rx_ch = SPI_TEST_DMA_RX_CH;
    }
    else
    {
        dma_tx_ch = SPI1_TX_DMA_CH;
        dma_rx_ch = SPI1_RX_DMA_CH;
    }

    if (status_success != dma_setup_channel(BOARD_APP_HDMA, dma_tx_ch, &ch_config, false))
    {
        return;
    }

    dma_default_channel_config(BOARD_APP_HDMA, &ch_config);
    ch_config.src_addr = core_local_mem_to_sys_address(HPM_CORE0, (uint32_t)&ptr->DATA);
    if (ptr == HPM_SPI0)
    {
        ch_config.dst_addr = core_local_mem_to_sys_address(HPM_CORE0, (uint32_t)&enc_spi_buff[0]);
    }
    else
    {
        ch_config.dst_addr = core_local_mem_to_sys_address(HPM_CORE0, (uint32_t)&enc_spi_buff[1]);
    }
    ch_config.src_mode = DMA_HANDSHAKE_MODE_HANDSHAKE;
    ch_config.src_width = DMA_TRANSFER_WIDTH_WORD;
    ch_config.src_addr_ctrl = DMA_ADDRESS_CONTROL_FIXED;
    ch_config.src_burst_size = DMA_NUM_TRANSFER_PER_BURST_1T;
    ch_config.dst_width = DMA_TRANSFER_WIDTH_WORD;
    ch_config.dst_addr_ctrl = DMA_ADDRESS_CONTROL_FIXED;
    ch_config.dst_mode = DMA_HANDSHAKE_MODE_NORMAL;
    ch_config.size_in_byte = 4;
    ch_config.en_infiniteloop = true;

    if (status_success != dma_setup_channel(BOARD_APP_HDMA, dma_rx_ch, &ch_config, false))
    {
        return;
    }
}

void SPI0_init_pins(void)
{
    HPM_IOC->PAD[IOC_PAD_PC06].FUNC_CTL = IOC_PC06_FUNC_CTL_SPI0_MISO;
    HPM_IOC->PAD[IOC_PAD_PC07].FUNC_CTL = IOC_PC07_FUNC_CTL_SPI0_MOSI;
    HPM_IOC->PAD[IOC_PAD_PC04].FUNC_CTL = IOC_PC04_FUNC_CTL_SPI0_SCLK | IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    HPM_IOC->PAD[IOC_PAD_PC05].FUNC_CTL = IOC_PC05_FUNC_CTL_SPI0_CS_0;
}

void SPI1_init_pins(void)
{
    HPM_IOC->PAD[IOC_PAD_PC12].FUNC_CTL = IOC_PC12_FUNC_CTL_SPI1_MISO;
    HPM_IOC->PAD[IOC_PAD_PC13].FUNC_CTL = IOC_PC13_FUNC_CTL_SPI1_MOSI;
    HPM_IOC->PAD[IOC_PAD_PC10].FUNC_CTL = IOC_PC10_FUNC_CTL_SPI1_SCLK | IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    HPM_IOC->PAD[IOC_PAD_PC11].FUNC_CTL = IOC_PC11_FUNC_CTL_SPI1_CS_0;
}

void mt6835_enc_init(void)
{
    SPI0_init_pins();
    SPI1_init_pins();
    spi_dma_read_init(HPM_SPI0);
    spi_dma_read_init(HPM_SPI1);
    trgm_dma_request_config(HPM_TRGM0, TRGM_DMACFG_2, HPM_TRGM0_DMA_SRC_PWM0_REQ0);
    trgm_dma_request_config(HPM_TRGM0, TRGM_DMACFG_3, HPM_TRGM0_DMA_SRC_PWM0_REQ1);
    dmamux_config(BOARD_APP_DMAMUX, MT_SPI_TX_DMAMUX_CH, HPM_DMA_SRC_MOT_2, true);
    dmamux_config(BOARD_APP_DMAMUX, MT_SPI_RX_DMAMUX_CH, MT_SPI_RX_DMA_REQ, true);
    dmamux_config(BOARD_APP_DMAMUX, SPI1_TX_DMAMUX_CH, HPM_DMA_SRC_MOT_3, true);
    dmamux_config(BOARD_APP_DMAMUX, SPI1_RX_DMAMUX_CH, HPM_DMA_SRC_SPI1_RX, true);
    dma_transfer_SPI_config(HPM_SPI0);
    dma_transfer_SPI_config(HPM_SPI1);
    dma_enable_channel(BOARD_APP_HDMA, SPI_TEST_DMA_TX_CH);
    dma_enable_channel(BOARD_APP_HDMA, SPI_TEST_DMA_RX_CH);
    dma_enable_channel(BOARD_APP_HDMA, SPI1_TX_DMA_CH);
    dma_enable_channel(BOARD_APP_HDMA, SPI1_RX_DMA_CH);
}

/* Watch index 0 = SPI0, 1 = SPI1. Only count frames consumed by the caller. */
volatile uint32_t mt6835_crc_errors[2];
volatile uint32_t mt6835_dma_errors[2];
volatile uint32_t mt6835_status_errors[2];

/* CRC-8 over registers 0x003..0x005, MSB first, init 0, polynomial 0x07. */
static uint8_t mt6835_crc8(uint32_t word)
{
    static const uint8_t table[16] = {
        0x00, 0x07, 0x0e, 0x09, 0x1c, 0x1b, 0x12, 0x15,
        0x38, 0x3f, 0x36, 0x31, 0x24, 0x23, 0x2a, 0x2d
    };
    uint8_t crc = 0;
    for (int shift = 28; shift >= 8; shift -= 4) {
        crc = (uint8_t)((crc << 4) ^ table[(crc >> 4) ^ ((word >> shift) & 0xfU)]);
    }
    return crc;
}

int motor_encoder_read(unsigned secondary, uint16_t *count)
{
    unsigned index = secondary ? 1U : 0U;
    unsigned channel = secondary ? SPI1_RX_DMA_CH : SPI_TEST_DMA_RX_CH;
    uint32_t status = dma_check_transfer_status(BOARD_APP_HDMA, channel);
    if (!(status & DMA_CHANNEL_STATUS_TC) ||
        (status & (DMA_CHANNEL_STATUS_ERROR | DMA_CHANNEL_STATUS_ABORT))) {
        mt6835_dma_errors[index]++;
        return 0;
    }
    uint32_t word = enc_spi_buff[index];
    if (mt6835_crc8(word) != (uint8_t)word) {
        mt6835_crc_errors[index]++;
        return 0;
    }
    if ((word >> 8) & 7U) {
        mt6835_status_errors[index]++;
        return 0;
    }
    /* Keep ANGLE[20:5] for robot_mc's 16-bit turn. */
    *count = (uint16_t)(word >> 16);
    return 1;
}

void EncSPI_Init(void)
{
    mt6835_enc_init();
}