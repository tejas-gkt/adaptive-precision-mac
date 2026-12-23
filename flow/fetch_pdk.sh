#!/usr/bin/env bash
# Download the SkyWater 130 nm high-density typical-corner Liberty file (Apache-2.0).
# The file is 12.8 MB, so it is fetched rather than committed. Pinned + checksummed.
set -euo pipefail
REV=df44b09f7fa26c05714b9670d860253315c9145d
SHA=ec0e1067a35c8bf20b11e58d1e8ac53326067e4dac84a125cc1b917a3518d0d9
OUT="$(cd "$(dirname "$0")/.." && pwd)/pdk/sky130hd_tt.lib"
mkdir -p "$(dirname "$OUT")"
if ! { [ -f "$OUT" ] && echo "$SHA  $OUT" | sha256sum -c --quiet - 2>/dev/null; }; then
  curl -fsSL -o "$OUT" "https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/$REV/flow/platforms/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib"
  echo "$SHA  $OUT" | sha256sum -c -
fi
echo "PDK ready: $OUT"
