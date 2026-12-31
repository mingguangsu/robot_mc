#include "drv_pin.h"
#include "hpm_gpio_drv.h"

volatile int cal_en = 0;

int user_pin_init(void)
{
    int ret = 0;
    /* Preload CAL_EN before enabling PC08, including during ADC zeroing. */
    gpio_write_pin(CAL0_GPIO, CAL0_PORT, CAL0_PIN, cal_en != 0);
    HPM_IOC->PAD[IOC_PAD_PC08].PAD_CTL &= ~IOC_PAD_PAD_CTL_OD_MASK;
    HPM_IOC->PAD[IOC_PAD_PC08].FUNC_CTL = IOC_PC08_FUNC_CTL_GPIO_C_08;
    gpio_set_pin_output(CAL0_GPIO, CAL0_PORT, CAL0_PIN);

    /* LED1: PA29 */
    HPM_IOC->PAD[IOC_PAD_PA29].FUNC_CTL = IOC_PA29_FUNC_CTL_GPIO_A_29;
    gpio_set_pin_output(LED1_GPIO, LED1_PORT, LED1_PIN);
    led1_off();

#if !ADC_TRIGGER_TRACE_PA28
    /* LED2: PA28 */
    HPM_IOC->PAD[IOC_PAD_PA28].FUNC_CTL = IOC_PA28_FUNC_CTL_GPIO_A_28;
    gpio_set_pin_output(LED2_GPIO, LED2_PORT, LED2_PIN);
    led2_off();
#endif
    return ret;
}

void set_cal_enable(void)
{
    gpio_write_pin(CAL0_GPIO, CAL0_PORT, CAL0_PIN, 1);
}

void set_cal_disable(void)
{
    gpio_write_pin(CAL0_GPIO, CAL0_PORT, CAL0_PIN, 0);
}