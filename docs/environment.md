# Environment

All results were produced on one machine: Windows 11 with WSL2
(Ubuntu 24.04), 16 cores, about 10 GB of RAM available to WSL.

| Tool | Version | Notes |
|---|---|---|
| RISC-V GNU toolchain | GCC 16.1.0 (`g6afcc4f6da9`) | `riscv-collab/riscv-gnu-toolchain`, `--with-arch=rv32gcv --with-abi=ilp32f` |
| Spike | 1.1.1-dev, commit `907862288f7b2af1afe533a4c74a5f33cc851830` | |
| Verilator | 5.024 | built from source |
| Python | 3.12.3 | packages pinned in `requirements.lock` (pykan 0.2.8, PyTorch 2.13.0) |
| Vivado | 2023.2 | native Windows install, batch TCL |
| cv32e40x | tag `0.10.0`, commit `18c88fd78a37f270c8301c552f5fd0f564d0ab20` | `hw/core` submodule |

Toolchain and simulators install under `~/tools` (`~/tools/riscv/bin`,
`~/tools/bin` on `PATH`). The scripts build into `~/build/kanrv/`.
`scripts/capture_env.sh` prints the installed versions.
