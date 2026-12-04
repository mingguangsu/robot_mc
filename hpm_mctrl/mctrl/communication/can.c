#include "can.h"
#include "osal.h"
#include "osal_event.h"
#include "timer.h"
#include "hardware_init.h"
#include "data_tab.h"

uint8_t CanTaskID;
uint8_t CanRecvTaskID;

void CanSendTaskInit(uint8_t task_id)
{
    CanTaskID = task_id;
    osal_start_timerEx(CanTaskID, PERIODIC_2ms_EVT, 2);
}

uint16_t CanSendProcessEvent(uint8_t task_id, uint16_t events)
{
    if (events & PERIODIC_2ms_EVT)
    {
        Led2Inv();
        CanSend_300();
        osal_start_timerEx(CanTaskID, PERIODIC_2ms_EVT, 2);
        return (events ^ PERIODIC_2ms_EVT);
    }
    return 0;
}

void CanRecvTaskInit(uint8_t task_id)
{
    CanRecvTaskID = task_id;
}

uint16_t CanRecvProcessEvent(uint8_t task_id, uint16_t events)
{
    mcan_rx_message_t RxMsg = {0};
    MCAN_Type *base = BOARD_APP_CAN_BASE;
    uint32_t Mode = 0;

    DataTabGet(0, &Mode);
    if ((events & CAN_RECV_FIFO0_EVT) && (task_id == CanRecvTaskID))
    {
        mcan_read_rxfifo(base, 0, &RxMsg);
        if (Mode == 0)          
        {
            
        }
        else if (Mode == 1)
        {
            
        }
        else if (Mode == 2)
        {
            
        }
        else
        {
            
        }
        return (events ^ CAN_RECV_FIFO0_EVT);
    }
    return 0;
}


int CanInit(void)
{
    int ret = 0;
    ret = cantp_init();
    return ret;
}

void CanSend_300(void)
{
    uint32_t FaultCode = 0;
    CanResp_t CanResp = {0};
    DataTabGet(0, &FaultCode);
    CanResp.sig.Fault_Code = FaultCode;
    CanResp.sig.Bus_Voltage = stcMotorCtrl.stcVoltage.voltagepu;
    CanResp.sig.Q_Axis_Current = stcMotorCtrl.stcCurrent.Iq;
    CanResp.sig.D_Axis_Current = stcMotorCtrl.stcCurrent.Id;
    /* 从表里面取出实际的数据，填充到发送结构中 */
    CanTpSend(BOARD_APP_CAN_BASE, CANFD_MOTOR_FEEDBACK, CanResp.buf, sizeof(CanResp));
}

