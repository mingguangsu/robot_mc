#ifndef ROBOT_MC_DRV_CAN_H
#define ROBOT_MC_DRV_CAN_H

#include <stdbool.h>
#include <stdint.h>

/* The protocol backend supplies the nominal rate and, for FD, the data
 * rate. A data rate of zero selects Classic CAN. */
bool drv_can_init(uint32_t nominal_baud, uint32_t data_baud, int tdc);

#endif
