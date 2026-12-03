#!/bin/bash
# Capture exact versions of the installed toolchain for docs/environment.md.
# Version queries only — does not run any project code.
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$HOME/tools/riscv/bin:$HOME/tools/bin:$PATH"
echo "riscv_gcc=$(riscv32-unknown-elf-gcc -dumpversion 2>/dev/null) ($(riscv32-unknown-elf-gcc --version | head -1))"
echo "spike=$(spike --help 2>&1 | head -1)"
echo "verilator=$(verilator --version 2>/dev/null)"
echo "cv32e40x_commit=$(git -C "$REPO/hw/core" rev-parse HEAD)"
echo "cv32e40x_tag=$(git -C "$REPO/hw/core" describe --tags)"
echo "verilator_apt=$(dpkg -s verilator 2>/dev/null | grep Version || echo none)"
echo "ubuntu=$(lsb_release -ds)"
echo "kernel=$(uname -r)"
echo "python_venv=$("$REPO/.venv/bin/python" --version 2>&1)"
echo "riscv_isa_sim_commit=$(git -C $HOME/tools/riscv-isa-sim rev-parse HEAD)"
echo "verilator_src_tag=$(git -C $HOME/tools/verilator describe --tags 2>/dev/null)"
