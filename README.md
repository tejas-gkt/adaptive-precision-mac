# Adaptive-precision MAC

A SIMD multiply-accumulate datapath in Verilog that switches between exact and approximate arithmetic on every
operation, according to how critical the work is. Critical work is always exact. For the rest, software gives an
error budget and the hardware finds the cheapest precision that stays inside it, by measuring its own error on
live data.

![Energy per MAC](results/energy.png)

## Result

Four lanes of 16x16 signed multiply with 40-bit accumulation, sky130, 125 MHz, compared with an always-exact
version of the same datapath:

| | Energy per MAC | Arithmetic logic only |
|---|---|---|
| Level 3 (16 low columns off), random data | **-26.0%** | -36.9% |
| Level 3, 5x5 blur on an image | **-22.3%** | -39.9% |
| Mixed critical and non-critical tasks, closed loop | **-5.7%** | -12.7% |
| Exact mode (the price of having the option) | +9.7% to +14.8% | +8.5% to +15.1% |
| Area | +16.5% | |

What this says:

* Level 1 does not pay for itself, and level 2 only does on random data (-7.9%, against +0.2% on the image). The
  saving is in level 3.
* A quarter to a third of the baseline's energy is in flops and their clock pins, which precision scaling cannot
  touch.
* The controller is a fixed cost: +49% area with one lane, +16.5% with four, +10.8% with eight.

So the idea is worth using on wide units where most of the work tolerates error, and not on a single MAC or
mostly critical work. Full tables: [results/results.md](results/results.md). Method and its limits:
[docs/METHOD.md](docs/METHOD.md).

## How it works

```
 in_a, in_b --> [S1 operands] --> 4 x apx_mult --> [S2 products] --> 4 x accumulate --> out_acc
 in_crit ----> apx_ctrl --level--^        ^                |
                  ^                       | replay exact   |
                  +------- |error| <------+---- compare <--+
```

1. **Column gating** (`rtl/apx_mult.v`). The multiplier's partial products are switched off in groups of low
   columns: 8, 12 or 16 of 32. Gated inputs stop toggling, and so do the adders under them. A constant equal to
   the average of the missing columns is added back, which keeps the mean error near zero.
2. **Criticality classes** (`in_crit`). Class 0 is exact, by construction. Classes 1 to 3 each have a cap on the
   level and a mean-error budget.
3. **Self-measurement** (`rtl/apx_ctrl.v`). Occasionally an operation runs twice, once at the level being tried
   and once exactly. The exact result is the one kept, so trying a cheaper level never harms the output. It costs
   one stall cycle, for example one in every 64 operations.
4. **Learning.** Eight samples make a decision. Above budget: one level more precise. Comfortably below budget
   at the next level: one level cheaper. If the data changes character, the level follows.

Image quality against the exact filter, 12-bit synthetic image:

| Filter | Level 1 | Level 2 | Level 3 |
|---|---|---|---|
| Blur | 90.5 dB | 79.4 dB | 65.7 dB |
| Sharpen | identical | 60.2 dB | 37.6 dB |

![Sharpen filter at each level](results/images.png)

## Run it

```
sudo apt install verilator python3-numpy
make test                       # about 30 s

sudo apt install yosys iverilog python3-matplotlib
flow/build_opensta.sh           # once, builds OpenSTA into /opt/sta (see the script for packages)
make char                       # regenerates results/, about 3 minutes on 4 cores
```

`make test` runs 11 checks, including every 8-bit operand pair at every level against a bit-level model
(342,400 multiplier checks in all), exactness of critical results with classes interleaved, each class settling
inside its budget, and recovery after the data turns adversarial.

## Using it

| Port | Meaning |
|---|---|
| `in_valid`, `in_ready`, `in_a`, `in_b`, `in_last` | operand stream; `in_last` ends a dot product |
| `in_crit` | class of this operation; 0 is critical |
| `cfg_max_level` | cap per class, 2 bits each, `{class3, class2, class1}` |
| `cfg_budget` | mean absolute error allowed per product, 16 bits per class, in units of 16 LSBs |
| `cfg_sample` | one sampling slot per 2^(4+n) operations |
| `force_exact` | overrides everything |
| `out_valid`, `out_acc`, `out_exact` | result; `out_exact` says every term was exact |

Budgets for reference, random data: mean absolute error is about 200 at level 1, 4,100 at level 2 and 74,000 at
level 3, out of a full scale of 2^30.

## Limits

* The budget bounds the *mean* error, not the worst case. The largest single error seen at level 3 was 532,486,
  about 0.05% of full scale. Work that needs a hard bound belongs in class 0 or under a lower cap.
* The compensation constant assumes random low bits. On structured data the error is larger; the loop then
  settles at a lower level.
* The controller learns one class at a time, so the first few thousand operations run more precisely than needed.
  In the mixed-task power run only the loose class had left exact mode.

## Files

```
rtl/apx_mac.v     top level       rtl/apx_mult.v  gated multiplier
rtl/apx_ctrl.v    controller      rtl/exact_mac.v baseline used for comparison
tb/               testbenches     scripts/        tests, workloads, characterization
flow/             synthesis, timing and power flow
```

MIT licensed.
