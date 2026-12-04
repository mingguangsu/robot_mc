#ifndef __DRV_PWM_H__
#define __DRV_PWM_H__

#include "board.h"
#include "hpm_pwmv2_drv.h"

#ifdef __cplusplus
extern "C" {
#endif

#define BOARD_PMSM0PWM			    HPM_PWM0//HPM_PWM1//
#define BOARD_PMSM0APP_PWM_IRQ		IRQn_PWM0//IRQn_PWM1//
#define PWM_DEAD_AREA_TICK		    (100)

#define motor0_clock_hz			    clock_get_frequency(BOARD_STEPPER0_MOTOR_CLOCK_SOURCE)

#define PWM_FREQUENCY			    (40000U) // 25 us control period
#define SYSTEM_FREQUENCY1		    (200)
#define SystemCoreClock			    (SYSTEM_FREQUENCY1 * 1000000L)  //CPU时钟

#define SPEED_PRESCALE			    (4)
#define INV_PWM_TICKS			    (SystemCoreClock / PWM_FREQUENCY)
#define INV_PWM_TBPRD			    (INV_PWM_TICKS >> 1)

#define PWM_AMP_LIM			        (10) //最小零矢量
#define MaxDuty			            (INV_PWM_TBPRD - 10)  //文件级局部变量
extern uint32_t hpm_pwm_reload;
#define PWM_RELOAD hpm_pwm_reload

#define BOARD_PMSM0_PWM_TRIG_CMP_INDEX_CURRENTLOOP (17U)        //(9U)

#define BOARD_PMSM0PWM_CMP_INDEX_0	    (0U)//(6U)//
#define BOARD_PMSM0PWM_CMP_INDEX_1	    (1U)//(7U)//
#define BOARD_PMSM0PWM_CMP_INDEX_2	    (2U)//(4U)//
#define BOARD_PMSM0PWM_CMP_INDEX_3	    (3U)//(5U)//
#define BOARD_PMSM0PWM_CMP_INDEX_4	    (4U)//(2U)//
#define BOARD_PMSM0PWM_CMP_INDEX_5	    (5U)//(3U)//

#define BOARD_BLDC_UH_PWM_OUTPIN	    (pwm_channel_0)
#define BOARD_BLDC_UL_PWM_OUTPIN	    (pwm_channel_1)
#define BOARD_BLDC_VH_PWM_OUTPIN	    (pwm_channel_2)
#define BOARD_BLDC_VL_PWM_OUTPIN	    (pwm_channel_3)
#define BOARD_BLDC_WH_PWM_OUTPIN	    (pwm_channel_4)
#define BOARD_BLDC_WL_PWM_OUTPIN	    (pwm_channel_5)

void pmsm_pwm_init(void);
/* PWM0 outputs 0..5: one software-force bit and two mode bits per output. */
#define BRIDGE_PWM_FORCE_BITS PWMV2_GLB_CTRL_SW_FORCE_SET(0x3FU)

ATTR_RAMFUNC void brake_all_pwm_output(PWMV2_Type *ptr);
uint32_t pwm_duty_set(uint16_t chn, float duty);
void SetPwmDuty50(void);
#ifdef __cplusplus
}
#endif
#endif	/* __DRV_PWM_H__ */
