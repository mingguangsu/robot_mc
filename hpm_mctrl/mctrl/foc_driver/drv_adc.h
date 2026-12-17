#ifndef __DRV_ADC_H__
#define __DRV_ADC_H__

#include <stdio.h>
#include "hpm_common.h"
#include "hpm_clock_drv.h"
#include "hpm_soc.h"
#include "hpm_soc_feature.h"
#include "pinmux.h"
#if !defined(CONFIG_NDEBUG_CONSOLE) || !CONFIG_NDEBUG_CONSOLE
#include "hpm_debug_console.h"
#endif
#include "hpm_gpio_drv.h"

#ifdef __cplusplus
extern "C" {
#endif

/*PMSM0 adc*/
#define BOARD_PMSM0_ADC_MODULE                  ADCX_MODULE_ADC16
#define BOARD_PMSM0_ADC_U_BASE                  HPM_ADC2
#define BOARD_PMSM0_ADC_V_BASE                  HPM_ADC3

/*udc temp adc*/
#define BOARD_APP_ADC16_UDC_CH                  (7U)      //母线
#define BOARD_APP_ADC16_TEMP_BOARD_CH           (2U)      //NTC_BOARD
#define BOARD_APP_ADC16_TEMP_MOTOR_CH           (3U)      //NTC_MOTOR
#define BOARD_APP_ADC16_REF_1D65_CH             (0U)      //1.65 REF
#define BOARD_APP_ADC16_CLK_NAME                (clock_adc2)
#define BOARD_APP_ADC16_CLK_BUS                 (clk_adc_src_ahb0)

#define BOARD_PMSM0_ADC_TRIG_FLAG               adc16_event_trig_complete
#define BOARD_PMSM0_ADC_CH_U                    (5U) /* PF28, MCU_ADC_1 */
#define BOARD_PMSM0_ADC_CH_V                    (4U) /* PF29, MCU_ADC_2 */
#define BOARD_PMSM0_ADC_CH_W                    (6U) /* PF30, MCU_ADC_3 */

#define BOARD_PMSM0_ADC_SEQ_DMA_SIZE_IN_4BYTES  (40U)
#define BOARD_PMSM0_ADC_TRG                     ADC16_CONFIG_TRG0A
#define BOARD_PMSM0_PWM_TRIG_CMP_INDEX          (16U)//(8U)
#define BOARD_PMSM0_PWM_TRIG_CMP_INDEX_CURRENTLOOP          (17U)//(9U)
#define BOARD_PMSM0_TRIGMUX_IN_NUM              HPM_TRGM0_INPUT_SRC_PWM0_TRGO_0//HPM_TRGM0_INPUT_SRC_PWM1_TRGO_0//HPM_TRGM0_INPUT_SRC_PWM0_CH8REF
#define BOARD_PMSM0_TRG_NUM                     TRGM_TRGOCFG_ADCX_PTRGI0A
#define BOARD_PMSM0_PWM_TRIGOUT_CH_ADC           (0U)
#define BOARD_PMSM0_PWM_TRIGOUT_CH_CURRENTLOOP   (1U)


#ifndef BOARD_RUNNING_CORE
#define BOARD_RUNNING_CORE HPM_CORE0
#endif

void pmsm_adc_init(void);
int16_t get_temp_motor(void);
bool motor_adc_pair_ready(void);
#ifdef __cplusplus
}
#endif
#endif /* __DRV_ADC_H__ */