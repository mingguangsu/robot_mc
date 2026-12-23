/*
 * preference_writer.c
 *
 *  Created on: Apr 13, 2020
 *      Author: ben
 */

#include <string.h>
#include "preference_writer.h"
#include "prefs_codec.h"
#include "prefs_defs.h"
#include "user_config.h"	// CAN_TIMEOUT (v1 schema unit migration)
#include "board.h"
#include "hpm_romapi.h"
#include "hpm_l1c_drv.h"
#include "motor_io.h"

#define N_SECTORS 2
#define PREFS_PAGE_SIZE 8192u
/* Two 8 KiB slots below 4 MiB, reserved in the HPM linker script. */
static const uint32_t sector_addr[2] = {0x803fc000U, 0x803fe000U};
static xpi_nor_config_t flash_config;
static int flash_ready;
static int block_valid(int sector, uint32_t *sequence, uint16_t *payload_len){
	return prefs_block_valid((const uint8_t *)sector_addr[sector], PREFS_PAGE_SIZE,
	                         sequence, payload_len);
}

void preference_writer_load(PreferenceWriter *pr){
	xpi_nor_config_option_t option;
    memcpy(&option, (const void *)0x80000400U, sizeof(option));
    unsigned mask = motor_irq_save();
    flash_ready = rom_xpi_nor_auto_config(HPM_XPI0, &flash_config, &option) == status_success;
    motor_irq_restore(mask);
    if (!flash_ready) return;
    uint32_t size, sector;
    if (rom_xpi_nor_get_property(HPM_XPI0, &flash_config, xpi_nor_property_total_size, &size) != status_success ||
        rom_xpi_nor_get_property(HPM_XPI0, &flash_config, xpi_nor_property_sector_size, &sector) != status_success ||
        size < 0x400000U || sector == 0 || PREFS_PAGE_SIZE % sector != 0) {
        flash_ready = 0;
        return;
    }
    uint32_t seq[N_SECTORS];
	uint16_t plen[N_SECTORS];
	int valid[N_SECTORS];

	for(int s = 0; s < N_SECTORS; s++){valid[s] = block_valid(s, &seq[s], &plen[s]);}

	int src = -1;
	if(valid[0] && valid[1]){src = (seq[1] > seq[0]) ? 1 : 0;}	// newest block wins
	else if(valid[0]){src = 0;}
	else if(valid[1]){src = 1;}

	if(src >= 0){
		/* 记录按 endpoint ID 写回 RAM；缺记录由 main.c 先调用
		 * config_apply_defaults() 补上的默认值保持不变 */
		uint16_t schema = prefs_block_schema((const uint8_t *)sector_addr[src]);
		(void)prefs_block_load((const uint8_t *)sector_addr[src], PREFS_PAGE_SIZE,
		                       prefs_entries, prefs_entry_count);
		if(schema == PREFS_SCHEMA_V1){
			/* schema 1 -> 2：can_timeout 从“控制周期”换成毫秒。只改 RAM；
			 * 下次保存写出的块已经是 schema 2，所以每次上电只换算一次。 */
			CAN_TIMEOUT = prefs_v1_cycles_to_ms(CAN_TIMEOUT);
		}
		pr->active_sector = src;
		pr->sequence = seq[src];
		pr->schema = PREFS_SCHEMA;
		pr->loaded = 1;
		return;
	}

	/* 擦除状态：默认值已经由 main.c 填好，这里只记录“没有块”。 */
	pr->active_sector = 0;		// so the first save targets sector 1
	pr->sequence = 0;
	pr->schema = PREFS_SCHEMA;
	pr->loaded = 0;
}

int preference_writer_save(PreferenceWriter *pr){
	int target = !pr->active_sector;
	uint32_t base = sector_addr[target];
	uint32_t sequence = pr->sequence + 1;
	const uint8_t *old_block = pr->loaded
	                         ? (const uint8_t *)sector_addr[pr->active_sector] : NULL;
	static _Alignas(4) uint8_t work[PREFS_HEADER_LEN + PREFS_MAX_PAYLOAD];
	size_t out_len = 0;
	int ok = 0;

	/* 序列化放在关中断之前：读 RAM + 读旧块（旧块在另一页，不会被擦）。
	 * 未知 ID 的记录会从旧块原样带到新块。 */
	if(prefs_block_build(work, sizeof(work), sequence, prefs_entries, prefs_entry_count,
	                     old_block, PREFS_PAGE_SIZE, &out_len) != PREFS_OK){
		return 0;
	}

	if (!flash_ready) return 0;
    unsigned mask = motor_irq_save();
    uint32_t offset = base - 0x80000000U;
    motor_watchdog_feed();
    ok = rom_xpi_nor_erase(HPM_XPI0, xpi_xfer_channel_auto, &flash_config, offset, PREFS_PAGE_SIZE) == status_success;
    if (ok) ok = rom_xpi_nor_program(HPM_XPI0, xpi_xfer_channel_auto, &flash_config,
                                     (const uint32_t *)work, offset, out_len) == status_success;
    l1c_dc_invalidate(base, PREFS_PAGE_SIZE);
    motor_irq_restore(mask);
    motor_watchdog_feed();
    if(!ok){return 0;}		// caller keeps the previous block as the active one

	/* Verify what actually landed in flash before pointing at it */
	uint32_t check_seq;
	uint16_t check_len;
	if(!block_valid(target, &check_seq, &check_len) || (check_seq != sequence)){return 0;}
	pr->active_sector = target;
	pr->sequence = sequence;
	pr->schema = PREFS_SCHEMA;
	pr->loaded = 1;
	return 1;
}

/* Erase the inactive page first, preserving the newest valid block until
 * the first page has been erased and verified. Called with gates disabled. */
int preference_writer_erase(PreferenceWriter *pr)
{
    if (!flash_ready) return 0;

    for (unsigned pass = 0; pass < N_SECTORS; ++pass) {
        unsigned sector = pass == 0 ? !pr->active_sector : pr->active_sector;
        uint32_t base = sector_addr[sector];
        unsigned mask = motor_irq_save();
        motor_watchdog_feed();
        int ok = rom_xpi_nor_erase(HPM_XPI0, xpi_xfer_channel_auto, &flash_config,
                                  base - 0x80000000U, PREFS_PAGE_SIZE) == status_success;
        l1c_dc_invalidate(base, PREFS_PAGE_SIZE);
        motor_irq_restore(mask);
        motor_watchdog_feed();

        /* Check every word, including data outside the current TLV payload. */
        const volatile uint32_t *page = (const volatile uint32_t *)base;
        for (unsigned i = 0; ok && i < PREFS_PAGE_SIZE / sizeof(uint32_t); ++i) {
            if (page[i] != UINT32_MAX) ok = 0;
        }
        if (!ok) {
            /* A failed erase can be partial. Do not retain a stale loaded flag. */
            uint32_t sequence;
            uint16_t payload_len;
            if (pr->loaded && !block_valid(pr->active_sector, &sequence, &payload_len)) {
                pr->loaded = 0;
                pr->sequence = 0;
            }
            return 0;
        }
    }

    pr->active_sector = 0;
    pr->sequence = 0;
    pr->schema = PREFS_SCHEMA;
    pr->loaded = 0;
    return 1;
}
