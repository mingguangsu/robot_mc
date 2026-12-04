#ifndef ROBOT_MC_CAN_TRANSPORT_H
#define ROBOT_MC_CAN_TRANSPORT_H

#include <stdint.h>
#include <stdbool.h>

#define CAN_STANDARD_ID 0u
#define CAN_EXTENDED_ID 1u

/* A CAN frame, protocol independent.  len is in bytes (already decoded from
 * the DLC), id_type is CAN_STANDARD_ID or CAN_EXTENDED_ID */
#define CAN_MAX_FRAME_BYTES		64

typedef struct{
	uint32_t id;
	uint32_t id_type;
	uint8_t  len;
	uint8_t  is_remote;
	uint8_t  is_fd;
	uint8_t  is_brs;
	uint8_t  data[CAN_MAX_FRAME_BYTES];
} can_frame_t;

/* Nonblocking transport operations. Return false for unavailable hardware,
 * an empty receive FIFO or a full transmit queue. Length is in bytes. */
bool can_rx_fetch(can_frame_t *frame);
bool can_send_frame_ex(uint32_t id, uint32_t id_type, bool remote, bool fd, bool brs,
                       const uint8_t *data, uint8_t len);

/* A backend returns the actual data bitrate (zero while unavailable). */
uint32_t motor_can_init(uint8_t protocol, uint32_t requested_baud);
uint8_t motor_can_tec(void);
uint8_t motor_can_rec(void);
uint8_t motor_can_lec(void);
#endif