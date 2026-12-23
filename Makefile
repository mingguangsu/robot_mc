BUILD_DIR = build
SES_BUILD ?= emBuild
SES_PROJECT = hpm_mctrl/mctrl/hpm6e00evk_flash_xip_debug/segger_embedded_studio/fix_duty_cycle.emProject
CONFIG ?= Debug

all:
	"$(SES_BUILD)" "$(SES_PROJECT)" -config $(CONFIG) -rebuild

$(BUILD_DIR):
	mkdir -p $@

ifeq ($(OS),Windows_NT)
PYTHON ?= py -3
else
PYTHON ?= python3
endif

endpoints:
	$(PYTHON) tools/gen_endpoints.py --params params.json --ids tools/endpoint_ids.json --out .

endpoints-check:
	$(PYTHON) tools/gen_endpoints.py --params params.json --ids tools/endpoint_ids.json --out . --check

check: endpoints-check
	$(PYTHON) tools/repo_contracts.py
	$(PYTHON) tools/test_repo_contracts.py

######################################
# host tests
#
# 纯逻辑模块（prefs_codec）不需要目标板，主机 gcc 就能跑。
######################################
HOSTCC ?= gcc
HOSTTEST = $(BUILD_DIR)/test_prefs_codec
HOSTTEST_CAN = $(BUILD_DIR)/test_can_cyberbeast
HOSTTEST_MOTION = $(BUILD_DIR)/test_motion_law
HOSTTEST_EP = $(BUILD_DIR)/test_endpoint_proto
HOSTTEST_GEAR = $(BUILD_DIR)/test_dual_gear
HOSTTEST_COG = $(BUILD_DIR)/test_cogging
HOSTTEST_SCOPE = $(BUILD_DIR)/test_scope_law
HOSTTEST_IPH = $(BUILD_DIR)/test_phase_current
HOSTTEST_DTC = $(BUILD_DIR)/test_dtc_comp
HOSTTEST_MTPA = $(BUILD_DIR)/test_mtpa

hosttest: $(BUILD_DIR)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_prefs_codec.c Core/Src/prefs_codec.c -lm -o $(HOSTTEST)
	./$(HOSTTEST)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_can_cyberbeast.c -lm -o $(HOSTTEST_CAN)
	./$(HOSTTEST_CAN)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_motion_law.c -lm -o $(HOSTTEST_MOTION)
	./$(HOSTTEST_MOTION)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_dual_gear.c -lm -o $(HOSTTEST_GEAR)
	./$(HOSTTEST_GEAR)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_cogging.c -lm -o $(HOSTTEST_COG)
	./$(HOSTTEST_COG)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_scope_law.c -lm -o $(HOSTTEST_SCOPE)
	./$(HOSTTEST_SCOPE)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_phase_current.c -lm -o $(HOSTTEST_IPH)
	./$(HOSTTEST_IPH)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_dtc_comp.c -lm -o $(HOSTTEST_DTC)
	./$(HOSTTEST_DTC)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_mtpa.c -lm -o $(HOSTTEST_MTPA)
	./$(HOSTTEST_MTPA)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_endpoint_proto.c Core/Src/endpoint.c -lm -o $(HOSTTEST_EP)
	./$(HOSTTEST_EP)
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_slcan_codec.c Core/Src/slcan_codec.c -lm -o $(BUILD_DIR)/test_slcan_codec
	./$(BUILD_DIR)/test_slcan_codec
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_overload_law.c -lm -o $(BUILD_DIR)/test_overload_law
	./$(BUILD_DIR)/test_overload_law
	$(HOSTCC) -std=gnu11 -O1 -Wall -Wextra -ICore/Inc tools/test_stall_law.c -lm -o $(BUILD_DIR)/test_stall_law
	./$(BUILD_DIR)/test_stall_law

# 上位机侧的 CAN 传输（rmc 包）：用 python-can 的 virtual 总线模拟设备，
# 不需要硬件/适配器，但要 `pip install python-can`（所以不并进 hosttest）。
# tools/mc_ep.py 已经是转发到 rmc 的 shim，所以这条覆盖的就是 rmc 的实现。
hosttest-py:
	$(PYTHON) tools/test_current_lab.py
	$(PYTHON) tools/test_encoder_lab.py
	$(PYTHON) tools/test_mc_ep_can.py

# rmc 包（tools/rmc，PyPI: robotmc）自己的测试：描述符/分片读写/属性树/tab 补全。
# 需要 `pip install pytest python-can`。
hosttest-rmc:
	$(PYTHON) -m pytest -q tools/rmc/tests


.PHONY: all endpoints endpoints-check check hosttest hosttest-py hosttest-rmc
