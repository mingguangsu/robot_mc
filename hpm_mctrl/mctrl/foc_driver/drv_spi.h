#ifndef __DRV_SPI_H__
#define __DRV_SPI_H__

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* MT6835 Rev.1.3 p.29: motor shaft RPM, lower bound included, upper excluded. */
#define MT6835_CAL_3200_6400_RPM  0U
#define MT6835_CAL_1600_3200_RPM  1U
#define MT6835_CAL_800_1600_RPM   2U
#define MT6835_CAL_400_800_RPM    3U
#define MT6835_CAL_200_400_RPM    4U
#define MT6835_CAL_100_200_RPM    5U
#define MT6835_CAL_50_100_RPM     6U
#define MT6835_CAL_25_50_RPM      7U

/* Primary encoder only, before PWM-triggered DMA. No EEPROM programming. */
#define MT6835_REG_AUTOCAL          0x00EU
#define MT6835_FREQ_MASK            0x70U

#ifndef MT6835_AUTOCAL_RANGE
#define MT6835_AUTOCAL_RANGE MT6835_CAL_1600_3200_RPM
#endif
extern volatile int mt6835_autocal_readback; /* 0..7 verified, -1 pending, -2 SPI, -3 mismatch */

#define DRV_SPI_ASSERT(x) if (!(x)) { while (1) {} }

/* 初始化函数 */
void EncSPI_Init(void);

/* 数据读取函数 */
uint32_t GetMt6701RawData2(void);
uint32_t GetMt6701RawData(void);

#ifdef __cplusplus
}
#endif
#endif /* __DRV_SPI_H__ */
