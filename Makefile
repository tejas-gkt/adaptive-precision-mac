# make test   RTL regression, needs Verilator 5 and numpy
# make lint   Verilator lint of the top module
# make pdk    download the SkyWater 130 nm Liberty file (12.8 MB, checksummed)
# make char   regenerate results/: needs Yosys, Icarus Verilog 12 and OpenSTA
.PHONY: test lint pdk char clean
test:
	python3 scripts/run_tests.py
lint:
	verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-GENUNNAMED -Wno-UNUSEDSIGNAL -Wno-UNOPTFLAT -Wno-WIDTHEXPAND -Wno-WIDTHTRUNC \
	  -Wno-UNUSEDPARAM -Wno-LATCH -Wno-PINCONNECTEMPTY -Wno-SYNCASYNCNET -Wno-MULTITOP -Wno-VARHIDDEN -Wno-BLKSEQ --top-module $(TOP) rtl/*.v
pdk:
	flow/fetch_pdk.sh
char: pdk
	python3 scripts/characterize.py
clean:
	rm -rf build
TOP = apx_mac
