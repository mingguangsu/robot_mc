#include "drv_pin.h"
#include "hpm_gpio_drv.h"

int pmsm_user_pin_init(void)
{
    int ret = 0;
    // PC08 init
    HPM_IOC->PAD[IOC_PAD_PC08].FUNC_CTL = IOC_PC08_FUNC_CTL_GPIO_C_08;
    gpio_set_pin_output(CAL0_GPIO, CAL0_PORT, CAL0_PIN);
    return ret;
}
