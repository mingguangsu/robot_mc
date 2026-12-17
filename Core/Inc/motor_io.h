#ifndef MOTOR_IO_H
#define MOTOR_IO_H
#include <stdint.h>

void motor_pwm_write(float u, float v, float w);
uint32_t motor_pwm_period(void);
int motor_pwm_worst_phase(uint32_t min_ticks);
void motor_adc_read(int *u, int *v, int *w, int *vbus, uint16_t aux[3]);
int motor_encoder_read(unsigned secondary, uint16_t *count);
unsigned motor_irq_save(void);
void motor_irq_restore(unsigned state);
void motor_gate(int enable);
void motor_led(int enable);
void motor_watchdog_feed(void);
void motor_reset(void);
#endif
