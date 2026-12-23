"""Stimulus generators. Each returns a list of (last, crit, a[4], b[4]) operations."""
import numpy as np

LANES = 4


def write(path, ops):
    def pack(v):
        return "".join(f"{int(x) & 0xFFFF:04x}" for x in reversed(v))
    with open(path, "w") as f:
        f.writelines(f"{int(l)} {c} {pack(a)} {pack(b)}\n" for l, c, a, b in ops)


def uniform(n, crit=1, terms=1, seed=1):
    """Uniform random 16-bit operands; crit may be a class or a list of classes to draw from."""
    r = np.random.default_rng(seed)
    a = r.integers(-32768, 32768, (n, LANES)); b = r.integers(-32768, 32768, (n, LANES))
    c = r.choice(np.atleast_1d(crit), n // terms + 1)
    return [((i + 1) % terms == 0, int(c[i // terms]), a[i], b[i]) for i in range(n)]


def adversarial(n, crit=1, seed=2):
    """Low operand bits stuck at 1: every dropped partial product is 1, the worst bias."""
    return [(1, c, a | 0xFF, b | 0xFF) for _, c, a, b in uniform(n, crit, 1, seed)]


def image(size=64, seed=3):
    """Synthetic 12-bit sensor image: gradient, discs, bars, text-like detail and shot noise."""
    r = np.random.default_rng(seed)
    y, x = np.mgrid[0:size, 0:size] / size
    img = 600 + 1500 * x + 500 * np.sin(9 * y)
    img[(x - .3) ** 2 + (y - .35) ** 2 < .035] = 3400
    img[(x - .72) ** 2 + (y - .7) ** 2 < .02] = 350
    img[(y > .82) & ((x * size).astype(int) % 6 < 3)] = 3000
    img += r.normal(0, np.sqrt(img) * .6)
    return np.clip(img, 0, 4095).astype(int)


def gaussian_kernel(k=5, sigma=1.1):
    g = np.exp(-(np.arange(k) - k // 2) ** 2 / (2 * sigma ** 2))
    g = np.outer(g, g); g /= g.sum()
    return np.round(g * 65536).astype(int)            # sums to ~2^16; peak fits in 16 bits


SHARPEN = np.array([[0, 0, -1, 0, 0], [0, -1, -2, -1, 0], [-1, -2, 17, -2, -1],
                    [0, -1, -2, -1, 0], [0, 0, -1, 0, 0]]) * 1900   # DC gain 1900


def convolve(img, ker, crit=1):
    """2-D convolution, four output pixels at a time. Pixels are scaled to use 15 bits."""
    n, k = img.shape[0], ker.shape[0]
    p = np.pad(img, k // 2, mode="edge") << 3
    ops = []
    for y in range(n):
        for x in range(0, n, LANES):
            for j in range(k):
                for i in range(k):
                    a = [p[y + j, x + l + i] for l in range(LANES)]
                    ops.append((j == k - 1 and i == k - 1, crit, a, [ker[j, i]] * LANES))
    return ops


def mixed(n_blocks=60, seed=4):
    """Three tasks sharing the unit: critical control loop, tight filter, loose image work."""
    r = np.random.default_rng(seed)
    conv = convolve(image(32), gaussian_kernel(), 3)
    ops, at = [], 0
    for _ in range(n_blocks):
        ops += uniform(24, 0, 6, int(r.integers(1 << 30)))
        ops += uniform(24, 1, 8, int(r.integers(1 << 30)))
        ops += [conv[(at + i) % len(conv)] for i in range(75)]; at += 75
    return ops
