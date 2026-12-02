# Makefile for AMD RDNA 3 (Radeon 780M) macOS Driver Project

CXX ?= clang++
CXXFLAGS ?= -std=c++17 -Wall -Wextra -Werror -O2
INCLUDES = -Isrc -Isrc/amd -Isrc/uapi -Isrc/winsys

TEST_BIN_DIR = build/tests
TESTS = $(TEST_BIN_DIR)/test_rdna3_discovery_uma \
        $(TEST_BIN_DIR)/test_rdna3_ip_dcn \
        $(TEST_BIN_DIR)/test_rdna3_ucode \
        $(TEST_BIN_DIR)/test_r3n_abi \
        $(TEST_BIN_DIR)/test_rdna3_chip \
        $(TEST_BIN_DIR)/test_vcn \
        $(TEST_BIN_DIR)/test_nvmtl_stats \
        $(TEST_BIN_DIR)/test_nvmtl_pcache \
        $(TEST_BIN_DIR)/test_f1_scan \
        $(TEST_BIN_DIR)/test_kiq_pm4 \
        $(TEST_BIN_DIR)/test_nvmtl_texpark \
        $(TEST_BIN_DIR)/test_nvmtl_dset_probe \
        $(TEST_BIN_DIR)/test_nvmtl_spirv_mask \
        $(TEST_BIN_DIR)/test_nvmtl_surfmark \
        $(TEST_BIN_DIR)/test_nvmtl_surfmark45 \
        $(TEST_BIN_DIR)/test_names \
        $(TEST_BIN_DIR)/test_mac_bash \
        $(TEST_BIN_DIR)/fwplan

.PHONY: all test clean kext fixtures bench

all: test

$(TEST_BIN_DIR):
	mkdir -p $(TEST_BIN_DIR)

$(TEST_BIN_DIR)/test_rdna3_discovery_uma: src/amd/rdna3_ip_discovery.cpp src/amd/rdna3_rebar_uma.cpp tests/test_rdna3_discovery_uma.cpp | $(TEST_BIN_DIR)
	$(CXX) $(CXXFLAGS) $(INCLUDES) $^ -o $@

$(TEST_BIN_DIR)/test_rdna3_ip_dcn: src/amd/rdna3_ip_blocks.cpp src/amd/rdna3_dcn314_scanout.cpp src/amd/rdna3_rebar_uma.cpp tests/test_rdna3_ip_dcn.cpp | $(TEST_BIN_DIR)
	$(CXX) $(CXXFLAGS) $(INCLUDES) $^ -o $@

$(TEST_BIN_DIR)/test_rdna3_ucode: src/amd/rdna3_ucode_extract.cpp tests/test_rdna3_ucode.cpp | $(TEST_BIN_DIR)
	$(CXX) $(CXXFLAGS) $(INCLUDES) $^ -o $@

$(TEST_BIN_DIR)/test_r3n_abi: src/uapi/r3n_user_client.cpp src/winsys/radv_r3n_winsys.cpp tests/test_r3n_abi.cpp | $(TEST_BIN_DIR)
	$(CXX) $(CXXFLAGS) $(INCLUDES) $^ -o $@

$(TEST_BIN_DIR)/test_rdna3_chip: tests/test_rdna3_chip.cpp src/amd/rdna3_chip.h tests/test_rdna3_chip_c.c | $(TEST_BIN_DIR)
	$(CC) -std=c99 -Wall -Wextra -Werror -Isrc/amd -c tests/test_rdna3_chip_c.c -o $(TEST_BIN_DIR)/test_rdna3_chip_c.o
	$(CXX) $(CXXFLAGS) $(INCLUDES) tests/test_rdna3_chip.cpp $(TEST_BIN_DIR)/test_rdna3_chip_c.o -o $@

$(TEST_BIN_DIR)/test_vcn: tests/test_vcn.c src/amd/vcn_v4_0_5.h src/amd/vcn_regs_strix.h src/phxbringup/PhxNativeABI.h | $(TEST_BIN_DIR)
	$(CC) -std=c11 -Wall -Wextra -Werror -Isrc/amd -Isrc/phxbringup tests/test_vcn.c -o $@

$(TEST_BIN_DIR)/test_names: tests/test_names.sh | $(TEST_BIN_DIR)
	cp $< $@ && chmod +x $@
$(TEST_BIN_DIR)/test_mac_bash: tests/test_mac_bash.sh | $(TEST_BIN_DIR)
	cp $< $@ && chmod +x $@

# the composite marks over PhxBringup, against the bench's model of the kext (test_nvmtl_surfmark45: a build without the selector)
$(TEST_BIN_DIR)/test_nvmtl_surfmark: tests/test_nvmtl_surfmark.c src/nmplugin/nvmtl_surfmark.h tools/bench/phxmock.c src/phxbringup/PhxNativeABI.h src/phxbringup/surfmark_gate.h | $(TEST_BIN_DIR)
	$(CC) -std=gnu11 -Wall -Wextra -Werror -Wno-unused-function -Itools/bench/include -Isrc/phxbringup -Isrc/amd tests/test_nvmtl_surfmark.c tools/bench/phxmock.c -lpthread -o $@
$(TEST_BIN_DIR)/test_nvmtl_surfmark45: $(TEST_BIN_DIR)/test_nvmtl_surfmark
	printf '#!/bin/sh\nPHXMOCK_KEXT45=1 exec %s\n' "$(abspath $<)" > $@ && chmod +x $@

$(TEST_BIN_DIR)/test_nvmtl_pcache: tests/test_nvmtl_pcache.c src/nmplugin/nvmtl_pcache.h src/nmplugin/nvmtl_stats.h | $(TEST_BIN_DIR)
	$(CC) -std=gnu11 -Wall -Wextra -Werror -Wno-unused-function -Itests/fake_mach tests/test_nvmtl_pcache.c -lpthread -o $@

$(TEST_BIN_DIR)/test_nvmtl_stats: tests/test_nvmtl_stats.c src/nmplugin/nvmtl_stats.h tests/fake_mach/mach/mach_vm.h | $(TEST_BIN_DIR)
	$(CC) -std=gnu11 -Wall -Wextra -Werror -Wno-unused-function -Itests/fake_mach tests/test_nvmtl_stats.c -lpthread -o $@

$(TEST_BIN_DIR)/test_f1_scan: tests/test_f1_scan.c src/phxbringup/f1_scan.h | $(TEST_BIN_DIR)
	$(CC) -std=c11 -Wall -Wextra -Werror tests/test_f1_scan.c -o $@

$(TEST_BIN_DIR)/test_kiq_pm4: tests/test_kiq_pm4.c tools/phxctl/kiq_pm4.h | $(TEST_BIN_DIR)
	$(CC) -std=c11 -Wall -Wextra -Werror tests/test_kiq_pm4.c -o $@

$(TEST_BIN_DIR)/test_nvmtl_spirv_mask: tests/test_nvmtl_spirv_mask.c src/nmplugin/nvmtl_spirv_mask.h | $(TEST_BIN_DIR)
	$(CC) -std=gnu11 -Wall -Wextra -Werror -Wno-unused-function tests/test_nvmtl_spirv_mask.c -o $@

$(TEST_BIN_DIR)/test_nvmtl_dset_probe: tests/test_nvmtl_dset_probe.c src/nmplugin/nvmtl_dset_probe.h | $(TEST_BIN_DIR)
	$(CC) -std=gnu11 -Wall -Wextra -Werror -Wno-unused-function tests/test_nvmtl_dset_probe.c -lpthread -o $@

$(TEST_BIN_DIR)/test_nvmtl_texpark: tests/test_nvmtl_texpark.c src/nmplugin/nvmtl_texpark.h | $(TEST_BIN_DIR)
	$(CC) -std=gnu11 -Wall -Wextra -Werror -Wno-unused-function tests/test_nvmtl_texpark.c -lpthread -o $@

# fwplan is a tool, not a test: built here so CI compiles it; `test` runs it on the Strix Point fixtures
$(TEST_BIN_DIR)/fwplan: tools/fwplan/fwplan.cpp src/amd/rdna3_ucode_extract.cpp | $(TEST_BIN_DIR)
	$(CXX) $(CXXFLAGS) $(INCLUDES) $^ -o $@

test: $(TESTS)
	@echo "=== Running RDNA 3 Driver Unit Tests ==="
	@for t in $(filter-out %/fwplan,$(TESTS)); do \
		echo "Running $$t..."; \
		$$t || exit 1; \
	done
	@if [ -e tests/fixtures/strix/gc_11_5_0_rlc.bin ]; then \
		echo "Running fwplan on the Strix Point fixtures..."; \
		$(TEST_BIN_DIR)/fwplan tests/fixtures/strix gc_11_5_0 sdma_6_1_0.bin > $(TEST_BIN_DIR)/fwplan_strix.txt || exit 1; \
		test $$(grep -vc '^#' $(TEST_BIN_DIR)/fwplan_strix.txt) -eq 17 || { echo "fwplan: expected 17 payloads"; exit 1; }; \
	fi
	@echo "All unit tests passed successfully!"

# the client bench: macOS tools that talk to PhxBringup, built for Linux against tools/bench (an IOKit shim and phxmock,
# a model of PhxBringup's user client) and run end to end before a hardware round
MESA ?= $(HOME)/opt/nullarc-cross/mesa
BENCH_CFLAGS = -std=gnu11 -Wall -Wextra -Werror -Wno-unused-parameter -Itools/bench/include -Isrc/phxbringup -Isrc/amd
$(TEST_BIN_DIR)/vcnjob_bench: tools/vcnjob/vcnjob.c tools/bench/phxmock.c src/amd/vcn_v4_0_5.h src/phxbringup/PhxNativeABI.h | $(TEST_BIN_DIR)
	$(CC) $(BENCH_CFLAGS) tools/vcnjob/vcnjob.c tools/bench/phxmock.c -o $@

bench: $(TEST_BIN_DIR)/vcnjob_bench
	@echo "=== client bench (phxmock) ==="
	$(TEST_BIN_DIR)/vcnjob_bench 16
	@! PHXMOCK_NOVCN=1 $(TEST_BIN_DIR)/vcnjob_bench 1 > /dev/null || { echo "vcnjob ran without VCN"; exit 1; }
	@if [ -d "$(MESA)/build-darwin" ]; then bash tools/bench/acd_bench.sh $(MESA); else echo "(no Mesa tree at MESA=$(MESA): acd_bench skipped)"; fi
	@echo "bench passed"

fixtures:
	bash tools/fetch_test_firmware.sh tests/fixtures/phoenix phoenix
	bash tools/fetch_test_firmware.sh tests/fixtures/strix strix

kext:
	@echo "Building PhxBringup.kext..."
	python3 tools/build_kext.py

clean:
	rm -rf build/
