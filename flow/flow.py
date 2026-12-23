"""Synthesis -> static timing -> SDF gate-level simulation -> VCD-annotated power.

Yosys/abc map to sky130_fd_sc_hd, OpenSTA times the netlist and writes SDF, Icarus runs
the netlist with those delays (so glitches are present in the VCD), and OpenSTA turns the
recorded activity into power. There is no place-and-route: wire load is zero and the clock
is ideal, so use the numbers for A/B comparison and not as sign-off.
"""
import os, re, shutil, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import liberty

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "pdk" / "sky130hd_tt.lib"
TRIM = ROOT / "pdk" / "sky130hd_tt_trim.lib"
BUILD = ROOT / "build"
STA = shutil.which("sta") or "/opt/sta/bin/sta"


def run(cmd, log=None, **kw):
    r = subprocess.run([str(c) for c in cmd], text=True, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, **kw)
    if log:
        Path(log).write_text(r.stdout)
    if r.returncode:
        raise RuntimeError(f"{' '.join(map(str, cmd))[:300]}\n{r.stdout[-3000:]}")
    return r.stdout


_cells = None
def cells():
    global _cells
    if _cells is None:
        _cells = liberty.split_cells(LIB.read_text())[1]
    return _cells


def prepare():
    if not LIB.exists():
        sys.exit("PDK missing: run flow/fetch_pdk.sh first")
    if not TRIM.exists():
        tmp = TRIM.with_suffix(f".{os.getpid()}")
        tmp.write_text(liberty.trim(LIB.read_text()))
        tmp.rename(TRIM)


def synth(name, top, srcs, params=None, period=8.0, defines=("SYNTH_SKY130",), flatten=True):
    """Map `top` to gates. Returns dict with netlist path, cell area, flop count."""
    prepare()
    d = BUILD / name
    d.mkdir(parents=True, exist_ok=True)
    net = d / "netlist.v"
    (d / "abc.constr").write_text("set_driving_cell sky130_fd_sc_hd__buf_2\nset_load 10.0 [all_outputs]\n")
    # The stock abc script rebuilds prefix adders as ripple chains (more than 2x slower on a
    # 40-bit adder), so map directly and keep the adder structure Yosys chose.
    ps = int(period * 1000 * 0.9)
    (d / "map.abc").write_text(f"strash\nifraig\nmap -B 0.9 -D {ps}\ntopo\nbuffer -c\ntopo\n"
                               f"upsize -D {ps}\ndnsize -D {ps}\nstime -p\n")
    chp = "".join(f" -set {k} {v}" for k, v in (params or {}).items())
    ys = f"""
read_liberty -lib -ignore_miss_func {LIB}
read_verilog -sv {' '.join('-D' + x for x in defines)} {' '.join(str(ROOT / s) for s in srcs)}
{'chparam' + chp + ' ' + top if chp else ''}
hierarchy -check -top {top}
synth -top {top} {'-flatten' if flatten else ''} -noabc
dfflibmap -liberty {TRIM}
opt
abc -constr {d}/abc.constr -liberty {TRIM} -script {d}/map.abc
setundef -zero
hilomap -hicell sky130_fd_sc_hd__conb_1 HI -locell sky130_fd_sc_hd__conb_1 LO
splitnets
opt_clean -purge
rename -hide c:*.* c:*[*
uniquify
hierarchy -top {top}
check -assert
stat -liberty {LIB}
write_verilog -noattr -noexpr -nohex -nodec {net}
"""
    (d / "synth.ys").write_text(ys)
    run(["yosys", "-q", "-l", d / "synth.log", d / "synth.ys"])
    log = (d / "synth.log").read_text()
    text = net.read_text()
    used = sorted(set(re.findall(r"\bsky130_fd_sc_hd__\w+", text)))
    (d / "cells.v").write_text("`timescale 1ns/1ps\n" + "\n".join(liberty.model(c, cells()[c]) for c in used))
    a = [float(x) for x in re.findall(r"Chip area for (?:top )?module .*?: *([\d.]+)", log)][-1]
    return dict(dir=d, netlist=net, top=top, area=a, period=period,
                flops=len(re.findall(r"^\s+sky130_fd_sc_hd__df\w+", text, re.M)),
                cells=len(re.findall(r"^\s+sky130_fd_sc_hd__\w+", text, re.M)))


def _setup(s, period):
    return f"""read_liberty {LIB}
read_verilog {s['netlist']}
link_design {s['top']}
create_clock -name clk -period {period} [get_ports clk]
set_input_delay 0.5 -clock clk [all_inputs -no_clocks]
set_output_delay 0.5 -clock clk [all_outputs]
set_input_transition 0.1 [all_inputs]
set_load 0.01 [all_outputs]
"""


def _fix_sdf(path):
    """OpenSTA writes delays as (min::max). Icarus reads the empty typical field as zero and
    says nothing, which silently turns a timed simulation into a zero-delay one. Fill in all
    three fields, and drop the all-zero wire delays.

    Clock gates get zero delay. Before clock-tree synthesis one gate drives hundreds of flops,
    and its unbuffered delay would show up as clock skew that a real, balanced tree removes.
    This matches the ideal clock used in timing analysis."""
    t = path.read_text()
    t = re.sub(r"\((-?[\d.]+)::(-?[\d.]+)\)", r"(\1:\2:\2)", t)
    t = re.sub(r"^\s*\(INTERCONNECT .*\n", "", t, flags=re.M)
    t = re.sub(r"\(CELL\s+\(CELLTYPE \S+\)\s+\(INSTANCE\)\s+\(DELAY\s+\(ABSOLUTE\s+\)\s+\)\s+\)", "", t)
    t = re.sub(r"\(IOPATH CLK GCLK .*\)$", "(IOPATH CLK GCLK (0:0:0) (0:0:0))", t, flags=re.M)
    assert "::" not in t.split("TIMESCALE")[1] and "IOPATH" in t
    path.write_text(t)


def sta(s, period=None):
    """Static timing. Adds wns/hold slack/critical path (ns) and writes SDF for simulation."""
    period = period or s["period"]
    d = s["dir"]
    tcl = d / "sta.tcl"
    tcl.write_text(_setup(s, period) + f"""
puts "SETUP [format %.4f [worst_slack -max]]"
puts "HOLD [format %.4f [worst_slack -min]]"
report_checks -path_delay max -fields {{slew cap}}
report_check_types -max_slew -max_cap -violators
write_sdf -divider . -no_timestamp -no_version {d}/netlist.sdf
exit
""")
    out = run([STA, "-exit", "-no_splash", tcl], d / "sta.rpt")
    _fix_sdf(d / "netlist.sdf")
    s["wns"] = float(re.search(r"SETUP (\S+)", out).group(1))
    s["hold"] = float(re.search(r"HOLD (\S+)", out).group(1))
    s["tmin"] = round(period - s["wns"], 3)
    return s


def power(s, vcd, scope, period=None, tag="p"):
    """Average power (mW) for the activity in `vcd`, split by OpenSTA group."""
    period = period or s["period"]
    tcl = s["dir"] / f"power_{tag}.tcl"
    tcl.write_text(_setup(s, period) + f"""
read_vcd -scope {scope} {vcd}
report_activity_annotation
report_power -digits 6
exit
""")
    out = run([STA, "-exit", "-no_splash", tcl], s["dir"] / f"power_{tag}.rpt")
    r = {}
    for g in ("Sequential", "Combinational", "Clock", "Total"):
        m = re.search(r"^%s\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)" % g, out, re.M)
        r[g.lower()] = float(m.group(4)) * 1e3
        if g == "Total":
            r["leakage"] = float(m.group(3)) * 1e3
    r["annotated"] = re.search(r"unannotated\s+(\d+)", out)
    r["annotated"] = int(r["annotated"].group(1)) if r["annotated"] else None
    return r


def iverilog(out, srcs, defines=(), params=None, top=None, sdf=False):
    cmd = ["iverilog", "-g2012", "-Wall", "-Wno-timescale", f"-I{ROOT}/tb", "-o", out]
    cmd += ["-gspecify", "-Ttyp"] if sdf else []
    cmd += [f"-D{d}" for d in defines]
    cmd += [f"-P{top}.{k}={v}" for k, v in (params or {}).items()]
    cmd += ["-s", top] if top else []
    return run(cmd + list(srcs))


def vvp(exe, *plus):
    out = run(["vvp", "-n", exe] + [f"+{p}" for p in plus])
    if "SDF WARNING" in out or "SDF ERROR" in out:
        raise RuntimeError("delays were not fully annotated:\n" + out[:2000])
    return out
