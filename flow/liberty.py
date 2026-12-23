"""Minimal Liberty helpers: split a library into cells, trim it, and emit simulation models.

Only the features needed for sky130_fd_sc_hd are handled: combinational functions,
posedge/negedge flops with optional async clear/preset, and the integrated clock gate.
"""
import re

# Cells the mapper is not allowed to choose. Clock gates and delay cells are only
# used when the RTL instantiates them by hand.
DONT_USE = re.compile(
    r"__(lpflow_|probe|macro_|decap|diode|sdf|sedf|edf|dl|clkdly|clkbuf|clkinv|bufbuf|bufinv|"
    r"ebuf|einv|dfbb|dfrb|dfsb|dfxb|dfrtn|fah|fa_|ha_|sdl|\w+_0$)")
MANUAL = re.compile(r"__(dlclkp_|dlygate4sd3_1$)")


def split_cells(text):
    """Return (header, {name: body}) by brace matching on `cell (...) {`."""
    cells, first = {}, None
    for m in re.finditer(r'^\s*cell\s*\(\s*"?([\w]+)"?\s*\)\s*\{', text, re.M):
        if first is None:
            first = m.start()
        depth, i = 1, m.end()
        while depth:
            nxt = re.compile(r"[{}]").search(text, i)
            depth += 1 if nxt.group() == "{" else -1
            i = nxt.end()
        cells[m.group(1)] = text[m.start():i]
    return text[:first], cells


def trim(text):
    """Library with only mappable cells, so abc cannot choose special-purpose cells."""
    head, cells = split_cells(text)
    return head + "\n".join(b for n, b in cells.items() if not DONT_USE.search(n)) + "\n}\n"


def pins(body):
    out = {}
    for m in re.finditer(r'\bpin\s*\(\s*"?(\w+)"?\s*\)\s*\{', body):
        depth, i = 1, m.end()
        while depth:
            nxt = re.compile(r"[{}]").search(body, i)
            depth += 1 if nxt.group() == "{" else -1
            i = nxt.end()
        out[m.group(1)] = body[m.end():i]
    return out


def attr(body, name):
    m = re.search(r'\b%s\s*:\s*"?([^";]+)"?\s*;' % name, body)
    return m.group(1).strip() if m else None


def area(body):
    return float(attr(body, "area"))


def _expr(f):
    f = re.sub(r"(\w+)\s*'", r"~\1", f)
    return f.replace("!", "~")


def model(name, body):
    """Verilog model with specify paths, so SDF delays from the timing tool can be applied."""
    p = pins(body)
    ins = [n for n, b in p.items() if attr(b, "direction") == "input"]
    outs = [n for n, b in p.items() if attr(b, "direction") == "output"]
    ports = ", ".join(["input " + i for i in ins] + ["output " + o for o in outs])
    s, spec = [f"module {name} ({ports});"], []
    if "clock_gating_integrated_cell" in body:
        s += ["  reg en;", "  always @(CLK or GATE) if (!CLK) en = GATE;", "  and g0 (GCLK, CLK, en);"]
        spec = ["(CLK => GCLK) = 0;"]
    elif re.search(r"\bff\s*\(", body):
        ck, nx = attr(body, "clocked_on"), _expr(attr(body, "next_state"))
        clr, pre = attr(body, "clear"), attr(body, "preset")
        ctl = clr or pre
        neg = ck.startswith("!")
        ckp = re.search(r"\w+", ck).group()
        sens = f"{'negedge' if neg else 'posedge'} {ckp}"
        s += ["  reg q;"]
        if ctl:
            rp = re.search(r"\w+", ctl).group()
            edge = "negedge" if ctl.startswith("!") else "posedge"
            s += [f"  always @({sens} or {edge} {rp})",
                  f"    if ({_expr(ctl)}) q <= 1'b{0 if clr else 1}; else q <= {nx};"]
        else:
            s += [f"  always @({sens}) q <= {nx};"]
        for o in outs:
            s.append(f"  buf b_{o} ({o}, q);")
            spec.append(f"({ckp} => {o}) = 0;")
            if ctl:
                spec.append(f"({rp} => {o}) = 0;")
    else:
        for o in outs:
            f = attr(p[o], "function")
            s.append(f"  wire w_{o} = {_expr(f)};\n  buf b_{o} ({o}, w_{o});")
            spec += [f"({i} => {o}) = 0;" for i in ins if re.search(r"\b%s\b" % i, f)]
    if spec:
        s += ["  specify"] + ["    " + x for x in spec] + ["  endspecify"]
    return "\n".join(s + ["endmodule\n"])
