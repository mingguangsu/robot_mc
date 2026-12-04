#ifndef __CAN_H__
#define __CAN_H__

#include "cantp.h"
#include <stdint.h>

#define CANFD_MTU               (64u)
#define CANFD_MOTOR_FEEDBACK    (0x300)

// Periodic Event for CAN Send Task
#define PERIODIC_2ms_EVT        (1 << 0u)

// Receive FIFO0 Event
#define CAN_RECV_FIFO0_EVT      (1 << 1u)


#pragma pack(push, 1)
typedef union
{
    uint8_t buf[CANFD_MTU];
    struct
    {
        uint8_t Motor_Mode : 8;
        uint8_t Enable_Status : 8;
        uint16_t Reserved : 16;
        uint32_t Actual_Position : 32;
        uint32_t Q_Axis_Current : 32;
        uint32_t D_Axis_Current : 32;
        uint16_t Bus_Voltage : 16;
        uint16_t Bus_Current : 16;
        uint16_t Winding_Temp : 16;
        uint16_t MOS_Temp : 16;
        uint8_t Fault_Code : 8;
    } sig;
} CanResp_t;

typedef union
{
    uint8_t buf[CANFD_MTU];
    struct
    {
        uint8_t MCU_Enable : 8;
        uint8_t Active_Discharge : 8;
        uint8_t Motor_Mode : 8;
        uint8_t Reserved : 8;
        uint32_t Target_Position : 32;
        uint32_t Target_Velocity : 32;
        uint32_t Target_Current : 32;
        uint32_t Target_Acceleration : 32;
        uint32_t Stiffness_Kp : 32;
        uint32_t Damping_Kd : 32;
        uint32_t Feedforward_Torque : 8;
    } sig;
} CanCtrl_t;
#pragma pack(pop)

extern uint8_t CanTaskID;
int CanInit(void);
void CanSend_300(void);
void CanSendTaskInit(uint8_t task_id);
uint16_t CanSendProcessEvent(uint8_t task_id, uint16_t events);

extern uint8_t CanRecvTaskID;
void CanRecvTaskInit(uint8_t task_id);
uint16_t CanRecvProcessEvent(uint8_t task_id, uint16_t events);

#endif  /* __CAN_H__ */