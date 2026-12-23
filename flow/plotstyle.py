"""Shared chart style: thin marks, recessive grid, colour-blind-checked series order."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
    "text.color": INK, "xtick.color": MUTED, "ytick.color": MUTED, "axes.titlesize": 10.5,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.spines.top": False,
    "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": .8,
    "axes.axisbelow": True, "xtick.major.size": 0, "ytick.major.size": 0, "legend.frameon": False,
    "lines.linewidth": 2, "figure.dpi": 150, "savefig.bbox": "tight"})


def hbars(ax, names, values, fmt="{:.2f}", colors=None):
    """Horizontal bars, first name on top, value at the tip."""
    y = range(len(names))[::-1]
    ax.barh(list(y), values, height=.55, color=colors or SERIES[0])
    ax.set_yticks(list(y), names, color=INK); ax.grid(axis="y", visible=False)
    m = max(values)
    for yy, v in zip(y, values):
        ax.text(v + m * .012, yy, fmt.format(v), va="center", color=INK, fontsize=8.5)
    ax.set_xlim(0, m * 1.15)
