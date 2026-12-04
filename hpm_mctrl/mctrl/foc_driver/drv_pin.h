#ifndef __DRV_PIN_H__
#define __DRV_PIN_H__

#include "board.h"
#ifdef __cplusplus
extern "C" {
#endif

#define CAL0_GPIO HPM_GPIO0
#define CAL0_PORT 0  
#define CAL0_PIN  8

#define CAL1_GPIO HPM_GPIO0
#define CAL1_PORT 0  
#define CAL1_PIN  28

int pmsm_user_pin_init(void);
#ifdef __cplusplus
}
#endif
#endif /* __DRV_PIN_H__ */