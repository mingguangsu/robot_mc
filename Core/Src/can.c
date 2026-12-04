/**
  ******************************************************************************
  * @file    can.c
  * @brief   This file provides code for the configuration
  *          of the CAN instances.
  ******************************************************************************
  * @attention
  *
  * <h2><center>&copy; Copyright (c) 2021 STMicroelectronics.
  * All rights reserved.</center></h2>
  *
  * This software component is licensed by ST under BSD 3-Clause license,
  * the "License"; You may not use this file except in compliance with the
  * License. You may obtain a copy of the License at:
  *                        opensource.org/licenses/BSD-3-Clause
  *
  ******************************************************************************
  */

/* Includes ------------------------------------------------------------------*/
#include "can.h"

/* USER CODE BEGIN 0 */
#include <string.h>
#include "hw_config.h"
#include "user_config.h"
#include "math_ops.h"
#include "structs.h"

static uint8_t protocol;
static uint32_t baud;
void motor_can_start(void){
    protocol = CAN_PROT == CAN_PROT_CYBERBEAST ? CAN_PROT_CYBERBEAST : CAN_PROT_LEGACY;
    baud = motor_can_init(protocol, CAN_BAUD);
}
uint8_t can_active_prot(void){return protocol;}
uint32_t can_active_baud(void){return baud;}
bool can_is_fd(void){return baud > CAN_FD_BAUD_THRESHOLD;}
void can_tx_init(CANTxMessage *msg){
    msg->dest_id = CAN_MASTER;
    msg->len = 7;
    msg->reply_var_a = CAN_VAR_POSITION;
    msg->reply_var_b = CAN_VAR_VELOCITY;
}
bool can_send_frame(uint32_t id, uint32_t type, const uint8_t *data, uint8_t len){
    return can_send_frame_ex(id, type, false, can_is_fd(), can_is_fd() && len > 8, data, len);
}
bool can_send_legacy(CANTxMessage *msg){
    return can_send_frame(msg->dest_id, CAN_STANDARD_ID, msg->data, msg->len);
}
void pack_reply(CANTxMessage *msg, uint8_t id, float p, float v, float t, float vb){
    int p_int = float_to_uint(p, P_MIN, P_MAX, 16);
    int v_int = float_to_uint(v, V_MIN, V_MAX, 12);
    int t_int = float_to_uint(t, -(I_MAX+SENSE_BUFFER)*KT*GR, (I_MAX+SENSE_BUFFER)*KT*GR, 12);
    int vb_int = float_to_uint(vb, VB_MIN, VB_MAX, 8);
    msg->dest_id = CAN_MASTER;
    msg->len = 7;
    msg->data[0] = id;
    msg->data[1] = p_int>>8;
    msg->data[2] = p_int&0xFF;
    msg->data[3] = v_int>>4;
    msg->data[4] = ((v_int&0xF)<<4) + (t_int>>8);
    msg->data[5] = t_int&0xFF;
    msg->data[6] = vb_int;
    }

/// CAN Command Packet Structure ///
/// 16 bit position command, between -4*pi and 4*pi
/// 12 bit velocity command, between -30 and + 30 rad/s
/// 12 bit kp, between 0 and 500 N-m/rad
/// 12 bit kd, between 0 and 100 N-m*s/rad
/// 12 bit feed forward torque, between -TORQUE_FS and +TORQUE_FS
/// （config.mit_tau_max，默认 5 N·m；0 时退回 I_MAX*KT*GR）
/// CAN Packet is 8 8-bit words
/// Formatted as follows.  For each quantity, bit 0 is LSB
/// 0: [position[15-8]]
/// 1: [position[7-0]]
/// 2: [velocity[11-4]]
/// 3: [velocity[3-0], kp[11-8]]
/// 4: [kp[7-0]]
/// 5: [kd[11-4]]
/// 6: [kd[3-0], torque[11-8]]
/// 7: [torque[7-0]]
void unpack_cmd(const can_frame_t *f, float *commands){// ControllerStruct * controller){
        int p_int = (f->data[0]<<8)|f->data[1];
        int v_int = (f->data[2]<<4)|(f->data[3]>>4);
        int kp_int = ((f->data[3]&0xF)<<8)|f->data[4];
        int kd_int = (f->data[5]<<4)|(f->data[6]>>4);
        int t_int = ((f->data[6]&0xF)<<8)|f->data[7];

        commands[0] = uint_to_float(p_int, P_MIN, P_MAX, 16);
        commands[1] = uint_to_float(v_int, V_MIN, V_MAX, 12);
        commands[2] = uint_to_float(kp_int, KP_MIN, KP_MAX, 12);
        commands[3] = uint_to_float(kd_int, KD_MIN, KD_MAX, 12);
        commands[4] = uint_to_float(t_int, -TORQUE_FS, TORQUE_FS, 12);
    //myprintf("Received   ");
    //myprintf("%.3f  %.3f  %.3f  %.3f  %.3f   %.3f", controller->p_des, controller->v_des, controller->kp, controller->kd, controller->t_ff, controller->i_q_ref);
    //myprintf("\n\r");
    }

/// Float Variable Read Reply ///
/// Response to a CAN_OP_READ_VAR request
/// 0:   [CAN ID]
/// 1:   [variable ID]
/// 2-5: [float32, little-endian]
void pack_float_reply(CANTxMessage *msg, uint8_t var_id, float value){
    msg->dest_id = CAN_MASTER;
    msg->len = 6;
    msg->data[0] = CAN_ID;
    msg->data[1] = var_id;
    memcpy(&msg->data[2], &value, sizeof(float));	// Cortex-M4 is little-endian
    }

/// Float Variable Pair Read Reply ///
/// Response to a 3-byte CAN_OP_READ_VAR request: two variables in one frame.
/// 0-3: [float32_a, little-endian]
/// 4-7: [float32_b, little-endian]
/// No room for the CAN_ID/var_id echo - the master matches replies to requests by order
void pack_float_pair_reply(CANTxMessage *msg, float value_a, float value_b){
    msg->dest_id = CAN_MASTER;
    msg->len = 8;
    memcpy(&msg->data[0], &value_a, sizeof(float));
    memcpy(&msg->data[4], &value_b, sizeof(float));
    }

/// Telemetry Reply ///
/// Reply to the ID-opcode protocol (opcodes 1-5): two variables as float32.
/// Sent with ID = (CAN_OP_TELEMETRY<<7) | CAN_ID, so the master identifies
/// the sender from the ID bits and the full payload carries data.
/// 0-3: [float32 var_a, little-endian]
/// 4-7: [float32 var_b, little-endian]
void pack_telemetry_reply(CANTxMessage *msg, uint8_t var_a, uint8_t var_b){
    float value_a = can_read_variable(var_a);
    float value_b = can_read_variable(var_b);
    msg->dest_id = (CAN_OP_TELEMETRY<<7) | CAN_ID;
    msg->len = 8;
    memcpy(&msg->data[0], &value_a, sizeof(float));
    memcpy(&msg->data[4], &value_b, sizeof(float));
    }

/// Unpack two float32s from a command frame ///
/// Returns 0 (and leaves the outputs unusable) if either is NaN,
/// so garbage frames can't inject NaN into the control loop
int can_unpack_two_floats(const can_frame_t *f, float *a, float *b){
    memcpy(a, &f->data[0], sizeof(float));
    memcpy(b, &f->data[4], sizeof(float));
    return !(isnan(*a) || isnan(*b));
    }

/// Look up a variable by ID for the float read protocol ///
/// Called from the commutation interrupt, so everything here must be fast
float can_read_variable(uint8_t var_id){
    switch(var_id){
        case CAN_VAR_POSITION:		return comm_encoder.angle_multiturn/GR;
        case CAN_VAR_VELOCITY:		return comm_encoder.velocity/GR;
        case CAN_VAR_I_Q:			return controller.i_q_filt;
        case CAN_VAR_I_D:			return controller.i_d_filt;
        case CAN_VAR_TORQUE:		return controller.i_q_filt*controller.kt_eff*GR;
        case CAN_VAR_V_BUS:			return controller.v_bus_filt;
        case CAN_VAR_V_Q:			return controller.v_q;
        case CAN_VAR_V_D:			return controller.v_d;
        case CAN_VAR_I_A:			return controller.i_a;
        case CAN_VAR_I_B:			return controller.i_b;
        case CAN_VAR_I_C:			return controller.i_c;
        case CAN_VAR_THETA_ELEC:	return comm_encoder.elec_angle;
        case CAN_VAR_FW_INT:		return controller.fw_int;
        case CAN_VAR_FAULT:			return (float)controller.fault;

        /* Read-only config and status.  All plain register/struct loads, so this
         * costs the interrupt nothing beyond the wider jump table */
        case CAN_VAR_P_MAX:			return P_MAX;
        case CAN_VAR_V_MAX:			return V_MAX;
        case CAN_VAR_KP_MAX:		return KP_MAX;
        case CAN_VAR_KD_MAX:		return KD_MAX;
        case CAN_VAR_I_MAX:			return I_MAX;
        case CAN_VAR_KT:			return KT;
        case CAN_VAR_GR:			return GR;
        case CAN_VAR_CAN_TIMEOUT:	return (float)CAN_TIMEOUT;
        /* 老协议的版本变量是 float32，编码成 major + 0.01*minor（本版 2.3.0 → 2.03，
         * minor 占百分位，0..99；见 main.h 的 _Static_assert）。
         * 完整版本（含 revision）读 endpoint system.fw_version_* */
        case CAN_VAR_VERSION:		return (float)FW_VERSION_MAJOR + 0.01f*(float)FW_VERSION_MINOR;
        case CAN_VAR_MODE:			return (float)state.state;

        /* Bus health, read straight from the FDCAN error counter / protocol
         * status registers (ECR: TEC[7:0], REC[14:8]; PSR: LEC[2:0]) */
        case CAN_VAR_CAN_TEC:		return (float)motor_can_tec();
        case CAN_VAR_CAN_REC:		return (float)motor_can_rec();
        case CAN_VAR_CAN_LEC:		return (float)motor_can_lec();

        default:					return NAN;		// unknown ID reads back NaN
        }
    }

/* USER CODE END 1 */

/************************ (C) COPYRIGHT STMicroelectronics *****END OF FILE****/
