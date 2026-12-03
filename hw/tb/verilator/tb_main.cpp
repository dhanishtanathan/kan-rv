// Verilator harness for tb_top (CP-0.2).
// Exit code: the value the program wrote to the MMIO exit register
// (low 16 bits), 124 on watchdog timeout. +max_cycles=N overrides the
// default watchdog of 5,000,000 cycles.
#include <cstdio>
#include <cstdlib>
#include <memory>

#include "Vtb_top.h"
#include "verilated.h"

int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  auto top = std::make_unique<Vtb_top>();

  vluint64_t kMaxCycles = 5000000;
  if (const char *arg = Verilated::commandArgsPlusMatch("max_cycles=")) {
    if (*arg) kMaxCycles = std::strtoull(arg + 12, nullptr, 10);
  }

  top->clk_i = 0;
  top->rst_ni = 0;
  for (int i = 0; i < 10; ++i) {
    top->clk_i = 1;
    top->eval();
    top->clk_i = 0;
    top->eval();
  }
  top->rst_ni = 1;

  vluint64_t cycles = 0;
  while (!Verilated::gotFinish() && !top->done_o && cycles < kMaxCycles) {
    top->clk_i = 1;
    top->eval();
    top->clk_i = 0;
    top->eval();
    ++cycles;
  }

  int rc;
  if (top->done_o) {
    const unsigned code = top->exit_code_o & 0xffffu;
    std::printf("[tb] program exited: code=%u after %llu cycles\n", code,
                (unsigned long long)cycles);
    rc = (int)code;
  } else {
    std::printf("[tb] WATCHDOG TIMEOUT after %llu cycles\n",
                (unsigned long long)cycles);
    rc = 124;
  }
  top->final();
  return rc;
}
