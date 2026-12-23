#!/usr/bin/env python3
"""RTL regression (Verilator). Exits non-zero if any check fails."""
import re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import workloads as W

ROOT = Path(__file__).resolve().parent.parent
B = ROOT / "build" / "tests"; B.mkdir(parents=True, exist_ok=True)
RTL = [ROOT / "rtl" / f for f in ("apx_mult.v", "apx_ctrl.v", "apx_mac.v", "exact_mac.v")]


def build(tag, top, srcs, defs=()):
    d = B / tag
    subprocess.run(["verilator", "--binary", "--timing", "-O3", "-Wno-fatal", "-Wno-lint", "-j", "2",
                    "--Mdir", d, "--top-module", top, *[f"-D{x}" for x in defs], *srcs],
                   check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return d / f"V{top}"


def mac(exe, name, ops, **plus):
    vec, out = B / f"{name}.vec", B / f"{name}.out"
    W.write(vec, ops)
    log = subprocess.run([exe, f"+vec={vec}", f"+out={out}", *[f"+{k}={v}" for k, v in plus.items()]],
                         text=True, capture_output=True, check=True).stdout
    r = {k: v for k, v in re.findall(r"(\w+)=(\w+)", log)}
    r = {k: (v if k == "level" else int(v)) for k, v in r.items()}
    r["rows"] = np.loadtxt(out, dtype=np.int64, ndmin=2)
    return r


def budgets(c1, c2, c3):
    """Budgets in product LSBs -> packed config (units of 16 LSBs)."""
    return f"{c3 // 16:04x}{c2 // 16:04x}{c1 // 16:04x}"


checks = []
def check(name, ok, detail=""):
    checks.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def main():
    with ThreadPoolExecutor(3) as ex:
        m, a, e = [f.result() for f in (
            ex.submit(build, "mult", "tb_mult", [ROOT / "tb/tb_mult.sv", RTL[0]]),
            ex.submit(build, "apx", "tb_mac", [ROOT / "tb/tb_mac.sv", *RTL]),
            ex.submit(build, "exact", "tb_mac", [ROOT / "tb/tb_mac.sv", *RTL], ["EXACT_DUT"]))]
    log = subprocess.run([m], text=True, capture_output=True).stdout
    check("multiplier vs bit-level model", "PASS" in log, log.splitlines()[0])

    r = mac(e, "base", W.uniform(20000, 0, 7), gaps=60)
    check("baseline MAC is exact", r["errors"] == 0, f"{r['results']} results")

    r = mac(a, "crit0", W.uniform(20000, 0, 7), gaps=60, budget=budgets(1 << 19, 1 << 19, 1 << 19))
    check("critical class is always exact", r["errors"] == 0 and r["stalls"] == 0
          and (r["rows"][:, 1] == 1).all(), f"{r['results']} results, {r['stalls']} stalls")

    r = mac(a, "mix", W.uniform(60000, [0, 1, 2, 3], 1), gaps=40, budget=budgets(1000, 20000, 400000))
    row = r["rows"]
    check("interleaved classes: critical results exact", r["errors"] == 0 and
          (row[row[:, 0] == 0][:, 3:] == 0).all(), f"{(row[:, 0] == 0).sum()} critical results")
    tail = row[len(row) // 2:]
    for c, b in ((1, 1000), (2, 20000), (3, 400000)):
        t = tail[tail[:, 0] == c]
        err = np.abs(t[:, 3:]).mean(); lv = np.bincount((t[:, 2] >> (2 * (c - 1))) & 3, minlength=4).argmax()
        check(f"class {c} settles at level {c} inside its budget", err <= b and lv == c,
              f"mean |error| {err:.0f} <= {b}, level {lv}")

    r = mac(a, "force", W.uniform(5000, [1, 2, 3], 1), force=1, budget="ffff" * 3)
    check("force_exact overrides every class", r["errors"] == 0 and (r["rows"][:, 3:] == 0).all())

    r = mac(a, "cap", W.uniform(20000, 3, 1), max="010000", budget="ffff" * 3)
    check("cfg_max_level caps the level", r["level"] == "010000", f"levels {r['level']}")

    # Data that suddenly breaks the compensation assumption: the loop must back off.
    b = 200000
    r = mac(a, "shift", W.uniform(16000, 3, 1) + W.adversarial(16000, 3) + W.uniform(16000, 3, 1, 9),
            budget=budgets(b, b, b))
    lv = r["rows"][:, 2] >> 4
    p1, p2, p3 = lv[12000:16000], lv[24000:32000], lv[44000:]
    onset = int(np.argmax(lv[16000:] < 3))
    e2 = np.abs(r["rows"][24000:32000, 3:]).mean()
    check("backs off when the data turns adversarial, then recovers",
          p1.min() == 3 and p2.max() < 3 and p3.min() == 3 and e2 <= b,
          f"level {p1.min()} -> {np.bincount(p2).argmax()} after {onset} ops -> {p3.min()}; mean |error| {e2:.0f} <= {b}")

    r = mac(a, "bw", W.uniform(32768, 3, 1), sample=2, budget="ffff" * 3)
    check("sampling cost matches the configured rate", r["stalls"] == 32768 // 64 or
          abs(r["stalls"] - 512) <= 2, f"{r['stalls']} stalls in {r['ops']} ops at 1/64")

    print(f"{sum(checks)}/{len(checks)} checks passed")
    sys.exit(not all(checks))


if __name__ == "__main__":
    main()
