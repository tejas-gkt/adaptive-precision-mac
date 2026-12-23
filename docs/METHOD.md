# How the numbers are produced

```
RTL --Yosys/abc--> sky130_fd_sc_hd netlist --OpenSTA--> timing report + SDF delays
                          |                                   |
                          +---------- Icarus Verilog <--------+
                                           |  netlist simulated with real cell delays
                                           v
                                          VCD --OpenSTA--> power
```

* **Library.** SkyWater 130 nm high-density cells, typical corner, 1.8 V, 25 C. `flow/fetch_pdk.sh`
  downloads the Liberty file at a pinned revision and checks its SHA-256.
* **Cell models.** `flow/liberty.py` writes the Verilog simulation models from the Liberty functions, so
  simulation and timing use one source.
* **Mapping.** The stock abc script in Yosys restructures prefix adders into ripple chains, which made a
  40-bit accumulator more than twice as slow. `flow/flow.py` maps directly instead.
* **Glitches count.** Simulation uses SDF delays, so spurious transitions are in the activity file. Every
  pin is annotated from simulation; no default toggle rate is used.

## What the numbers leave out

* No placement or routing. Wire load is zero, so absolute power and delay are optimistic.
* The clock is ideal, through clock gates too. Flop clock pins are counted; clock-tree buffers are not.
* One process corner. Hold is checked only with an ideal clock.
* Nothing here has been to silicon.

Use the figures to compare designs built by the same flow, not as sign-off values.

## Tools used

Yosys 0.33, Icarus Verilog 12.0, Verilator 5.020 (all from Ubuntu 24.04), and OpenSTA built from source by
`flow/build_opensta.sh` at a pinned commit.
