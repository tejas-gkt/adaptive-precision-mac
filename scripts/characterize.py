#!/usr/bin/env python3
"""Regenerate every number and figure in results/ (about 3 minutes on 4 cores).

  area, timing   Yosys + OpenSTA, sky130_fd_sc_hd typical corner
  error, PSNR    RTL simulation
  power          gate-level simulation with SDF delays -> VCD -> OpenSTA
"""
import json, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "flow"), str(ROOT / "scripts")]
import flow, run_tests as T, workloads as W
import plotstyle as S
from plotstyle import plt

RES = ROOT / "results"; RES.mkdir(exist_ok=True)
PERIOD = 8.0
SRC = ["rtl/apx_mac.v", "rtl/apx_mult.v", "rtl/apx_ctrl.v", "rtl/exact_mac.v"]
MAX = ["ffff"] * 3                                    # a budget that never binds
CAP = {0: "000000", 1: "010101", 2: "101010", 3: "111111"}
pool = ThreadPoolExecutor(4)


def implement(name, top, params):
    return flow.sta(flow.synth(name, top, SRC, params, PERIOD))


def gls_power(s, name, ops, warm, **plus):
    d = s["dir"]; vec, vcd = d / f"{name}.vec", d / f"{name}.vcd"
    W.write(vec, ops)
    log = flow.vvp(d / "gls", f"vec={vec}", f"vcd={vcd}", f"from={warm}", *[f"{k}={v}" for k, v in plus.items()])
    r = dict(x.split("=") for x in log.split("RESULT ")[1].split("\n")[0].split())
    assert r["errors"] == "0", log
    p = flow.power(s, vcd, "tb_mac/dut", tag=name); vcd.unlink()
    assert p["annotated"] == 0
    n, cyc = int(r["rec_ops"]), int(r["rec_cycles"])
    e = 1e0 * p["total"] * cyc * PERIOD / n / 4      # mW * ns = pJ, per lane-operation
    return dict(p, level=r["level"], ops=n, cycles=cyc, pj_per_mac=e, comb_pj=p["combinational"] * cyc * PERIOD / n / 4)


def main():
    out = {"period_ns": PERIOD}
    # ---- area and timing ---------------------------------------------------------------
    jobs = {"exact": ("exact_mac", {"LANES": 4}), "star": ("exact_mac", {"LANES": 4, "USE_STAR": 1}),
            "apx": ("apx_mac", {"LANES": 4}), "exact1": ("exact_mac", {"LANES": 1}), "apx1": ("apx_mac", {"LANES": 1}),
            "exact8": ("exact_mac", {"LANES": 8}), "apx8": ("apx_mac", {"LANES": 8})}
    impl = {k: f.result() for k, f in {k: pool.submit(implement, k, *v) for k, v in jobs.items()}.items()}
    out["impl"] = {k: {x: s[x] for x in ("area", "cells", "flops", "tmin", "wns", "hold")} for k, s in impl.items()}

    # ---- arithmetic error, uniform operands ----------------------------------------------
    exe = T.build("apx", "tb_mac", [ROOT / "tb/tb_mac.sv", *T.RTL])
    ops = W.uniform(60000, 3, 1, 11)
    ab = np.array([o[2] for o in ops]) * np.array([o[3] for o in ops])
    out["error"] = {}
    for lv in (1, 2, 3):
        rows = T.mac(exe, f"err{lv}", ops, max=CAP[lv], budget="".join(MAX))["rows"]
        keep = np.arange(len(rows)) > 4000
        keep &= rows[:, 1] == 0
        e = rows[keep][:, 3:].astype(float); x = ab[keep][:, ::-1].astype(float)
        nz = np.abs(x) > 0
        out["error"][lv] = dict(mean=e.mean(), mean_abs=np.abs(e).mean(), max_abs=np.abs(e).max(),
                                nmed=np.abs(e).mean() / 2 ** 30, mred=(np.abs(e[nz]) / np.abs(x[nz])).mean())

    # ---- image filters ---------------------------------------------------------------------
    img = W.image()
    kernels = {"blur": (W.gaussian_kernel(), 65536 * 8), "sharpen": (W.SHARPEN, 1900 * 8)}
    out["psnr"], pics = {}, {}
    for kn, (ker, scale) in kernels.items():
        conv = W.convolve(img, ker)
        # exact reference in the same order the hardware produces results
        p = np.pad(img, 2, mode="edge")
        ref = sum(ker[j, i] * p[j:j + 64, i:i + 64] for j in range(5) for i in range(5)) * 8 / scale
        for lv in (1, 2, 3):
            rows = T.mac(exe, f"{kn}{lv}", conv * 2, max=CAP[lv], budget="".join(MAX))["rows"][-1024:]
            err = rows[:, 3:][:, ::-1].reshape(64, 64) / scale
            res = np.clip(np.round(ref + err), 0, 4095)
            mse = np.mean((res - np.clip(np.round(ref), 0, 4095)) ** 2)
            out["psnr"][f"{kn}_L{lv}"] = 10 * np.log10(4095 ** 2 / mse) if mse else float("inf")
            pics[kn, lv] = res
        pics[kn, 0] = np.clip(np.round(ref), 0, 4095)

    # ---- power ------------------------------------------------------------------------------
    for k in ("exact", "apx"):
        s = impl[k]
        flow.iverilog(s["dir"] / "gls", [ROOT / "tb/tb_mac.sv", s["netlist"], s["dir"] / "cells.v"], top="tb_mac", sdf=True,
                      defines=[f'SDF="{s["dir"]}/netlist.sdf"', f"PERIOD={PERIOD}"] + (["EXACT_DUT"] if k == "exact" else []))
    u = W.uniform(1200, 3, 25, 5)
    im = W.convolve(img, W.gaussian_kernel(), 3)[25 * 500:25 * 500 + 1200]
    mx = W.mixed(10)
    f = {}
    f["exact/uniform"] = pool.submit(gls_power, impl["exact"], "uniform", u[600:], 100)
    f["exact/image"] = pool.submit(gls_power, impl["exact"], "image", im[600:], 100)
    f["exact/mixed"] = pool.submit(gls_power, impl["exact"], "mixed", mx[738:], 1)
    for lv, warm in ((0, 100), (1, 240), (2, 500), (3, 700)):
        for n, o in (("uniform", u), ("image", im)):
            f[f"L{lv}/{n}"] = pool.submit(gls_power, impl["apx"], f"{n}{lv}", o[700 - warm:], warm, max=CAP[lv],
                                          budget="".join(MAX), sample=0, sample2=4)
    f["adaptive/mixed"] = pool.submit(gls_power, impl["apx"], "mixed", W.uniform(740, 3, 1, 8)[:-1] + mx[738:], 740,
                                      budget=T.budgets(1000, 20000, 200000), sample=0, sample2=4)
    out["power"] = {k: v.result() for k, v in f.items()}
    (RES / "results.json").write_text(json.dumps(out, indent=1, default=float))
    report(out, pics, img)


def report(o, pics, img):
    P, I, E = o["power"], o["impl"], o["error"]
    pct = lambda a, b: f"{100 * (a / b - 1):+.1f}%"
    t = ["# Measured results", "", "Generated by `scripts/characterize.py`; raw values in `results.json`.",
         "sky130_fd_sc_hd, typical corner, 1.8 V, 25 C, 125 MHz. Synthesis only: no wire load, ideal clock.", "",
         "## Area and timing", "", "| Design | Lanes | Cell area (um2) | vs exact | Flops | Min period (ns) |", "|---|---|---|---|---|---|"]
    for k, n, l, b in (("exact", "Exact baseline", 4, "exact"), ("star", "Exact, `a * b`", 4, "exact"), ("apx", "Adaptive", 4, "exact"),
                       ("exact1", "Exact baseline", 1, "exact1"), ("apx1", "Adaptive", 1, "exact1"),
                       ("exact8", "Exact baseline", 8, "exact8"), ("apx8", "Adaptive", 8, "exact8")):
        t.append(f"| {n} | {l} | {I[k]['area']:,.0f} | {pct(I[k]['area'], I[b]['area'])} | {I[k]['flops']} | {I[k]['tmin']:.2f} |")
    t += ["", "## Energy per multiply-accumulate", "",
          "Gate-level, SDF-annotated activity. \"Logic only\" leaves out flops and their clock pins.", "",
          "| Workload | Design | Energy (pJ) | vs exact | Logic only (pJ) | vs exact |", "|---|---|---|---|---|---|"]
    for w in ("uniform", "image"):
        b = P[f"exact/{w}"]
        for k, n in (("exact", "Exact baseline"), ("L0", "Adaptive, exact"), ("L1", "Adaptive, level 1"), ("L2", "Adaptive, level 2"), ("L3", "Adaptive, level 3")):
            p = P[f"{k}/{w}"]
            t.append(f"| {w} | {n} | {p['pj_per_mac']:.2f} | {pct(p['pj_per_mac'], b['pj_per_mac'])} | {p['comb_pj']:.2f} | {pct(p['comb_pj'], b['comb_pj'])} |")
    b, p = P["exact/mixed"], P["adaptive/mixed"]
    t += [f"| mixed criticality | Exact baseline | {b['pj_per_mac']:.2f} | +0.0% | {b['comb_pj']:.2f} | +0.0% |",
          f"| mixed criticality | Adaptive, closed loop | {p['pj_per_mac']:.2f} | {pct(p['pj_per_mac'], b['pj_per_mac'])} | {p['comb_pj']:.2f} | {pct(p['comb_pj'], b['comb_pj'])} |",
          "", "## Error of a single product, uniform random operands", "",
          "| Level | Columns dropped | Mean error | Mean abs error | Max abs error | NMED | MRED |", "|---|---|---|---|---|---|---|"]
    for lv in (1, 2, 3):
        e = E[lv]
        t.append(f"| {lv} | {4 + 4 * lv} of 32 | {e['mean']:.0f} | {e['mean_abs']:,.0f} | {e['max_abs']:,.0f} | {e['nmed']:.1e} | {e['mred']:.1e} |")
    t += ["", "## 5x5 image filters, 12-bit synthetic image, against the exact result", "", "| Filter | Level 1 | Level 2 | Level 3 |", "|---|---|---|---|"]
    for k in ("blur", "sharpen"):
        t.append(f"| {k} | " + " | ".join("identical" if np.isinf(o["psnr"][f"{k}_L{l}"]) else f"{o['psnr'][f'{k}_L{l}']:.1f} dB" for l in (1, 2, 3)) + " |")
    (RES / "results.md").write_text("\n".join(t) + "\n")

    names = ["Exact baseline", "Adaptive, exact", "Adaptive, level 1", "Adaptive, level 2", "Adaptive, level 3"]
    fig, ax = plt.subplots(1, 2, figsize=(9, 2.5), sharey=True)
    for x, w in zip(ax, ("uniform", "image")):
        S.hbars(x, names, [P[f"{k}/{w}"]["pj_per_mac"] for k in ("exact", "L0", "L1", "L2", "L3")],
                colors=["#a3a3a3"] + [S.SERIES[0]] * 4)
        x.set_title({"uniform": "Uniform random operands", "image": "5x5 blur on an image"}[w]); x.set_xlabel("Energy per MAC (pJ)")
    fig.tight_layout(); fig.savefig(RES / "energy.png"); plt.close(fig)

    fig, ax = plt.subplots(1, 5, figsize=(10, 2.3))
    for x, (im, n) in zip(ax, [(img, "Input"), (pics["sharpen", 0], "Sharpen, exact")] + [(pics["sharpen", l], f"Sharpen, level {l}") for l in (1, 2, 3)]):
        x.imshow(im, cmap="gray", vmin=0, vmax=4095); x.set_title(n, fontsize=8.5); x.axis("off")
    fig.tight_layout(); fig.savefig(RES / "images.png"); plt.close(fig)


if __name__ == "__main__":
    main()
