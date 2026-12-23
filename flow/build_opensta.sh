#!/usr/bin/env bash
# Build OpenSTA (timing + power) from source into /opt/sta. Needs root for /opt.
# Ubuntu 24.04 packages: cmake ninja-build swig tcl-dev libeigen3-dev bison flex libfl-dev
#                        zlib1g-dev autoconf automake libtool libgtest-dev
set -euo pipefail
WORK=${1:-/tmp/opensta-build}; mkdir -p "$WORK"; cd "$WORK"
[ -d cudd ] || git clone --depth 1 https://github.com/davidkebo/cudd
[ -d OpenSTA ] || { git init -q OpenSTA; git -C OpenSTA fetch -q --depth 1 https://github.com/The-OpenROAD-Project/OpenSTA cff148051c1ac0eef12cebe16b2bef7ff78ae849; git -C OpenSTA checkout -q FETCH_HEAD; }
( cd cudd && touch aclocal.m4 configure Makefile.in config.h.in && ./configure --prefix=/opt/cudd && make -j"$(nproc)" && make install )
cmake -G Ninja -S OpenSTA -B build -DCUDD_DIR=/opt/cudd -DCMAKE_BUILD_TYPE=Release
ninja -C build sta
mkdir -p /opt/sta/bin && cp "$(find build OpenSTA -maxdepth 2 -name sta -type f -perm /1 | head -1)" /opt/sta/bin/
echo "Installed /opt/sta/bin/sta"
