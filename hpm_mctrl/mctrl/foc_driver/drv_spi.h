#ifndef __DRV_SPI_H__
#define __DRV_SPI_H__

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DRV_SPI_ASSERT(x) if (!(x)) { while (1) {} }

/* 初始化函数 */
void EncSPI_Init(void);

/* 数据读取函数 */
uint32_t GetMt6701RawData(void);
uint32_t GetMt6701RawData2(void);

#ifdef __cplusplus
}
#endif
#endif /* __DRV_SPI_H__ */
