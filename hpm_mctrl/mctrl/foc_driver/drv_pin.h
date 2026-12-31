#ifndef __DRV_PIN_H__
#define __DRV_PIN_H__

#include "board.h"
#ifdef __cplusplus
extern "C" {
#endif

#define CAL0_GPIO HPM_GPIO0
#define CAL0_PORT GPIO_DO_GPIOC
#define CAL0_PIN  8

#define CAL1_GPIO HPM_GPIO0
#define CAL1_PORT GPIO_DO_GPIOC  
#define CAL1_PIN  14

#define LED1_GPIO HPM_GPIO0
#define LED1_PORT GPIO_DO_GPIOA  /* PA端口 */
#define LED1_PIN  29 /* PA29 */
/* PA28: 0 = LED2, 1 = raw ADC trigger, 4 = reload-to-CMP17 marker. */
#ifndef ADC_TRIGGER_TRACE_PA28
#define ADC_TRIGGER_TRACE_PA28 0
#endif

#if !ADC_TRIGGER_TRACE_PA28
#define LED2_GPIO HPM_GPIO0
#define LED2_PORT GPIO_DO_GPIOA  /* PA端口 */
#define LED2_PIN  28 /* PA28 */
#endif

#define led1_on()                                          \
    do                                                    \
    {                                                     \
        gpio_write_pin(LED1_GPIO, LED1_PORT, LED1_PIN, 1); \
    } while (0)

#define led1_off()                                         \
    do                                                    \
    {                                                     \
        gpio_write_pin(LED1_GPIO, LED1_PORT, LED1_PIN, 0); \
    } while (0)

#define led1_inv()                                         \
    do                                                    \
    {                                                     \
        gpio_toggle_pin(LED1_GPIO, LED1_PORT, LED1_PIN);   \
    } while (0)

#if ADC_TRIGGER_TRACE_PA28
#define led2_on()  ((void)0)
#define led2_off() ((void)0)
#define led2_inv() ((void)0)
#else
#define led2_on()                                      \
    do                                                \
    {                                                 \
        gpio_write_pin(LED2_GPIO, LED2_PORT, LED2_PIN, 1); \
    } while (0)

#define led2_off()                                     \
    do                                                \
    {                                                 \
        gpio_write_pin(LED2_GPIO, LED2_PORT, LED2_PIN, 0); \
    } while (0)

#define led2_inv()                                   \
    do                                              \
    {                                               \
        gpio_toggle_pin(LED2_GPIO, LED2_PORT, LED2_PIN); \
    } while (0)
#endif

extern volatile int cal_en;
int user_pin_init(void);
#ifdef __cplusplus
}
#endif
#endif /* __DRV_PIN_H__ */