// KAN-RV custom instructions for Spike (loaded with --extlib, enabled with
// the ISA suffix _xkanrv). Semantics: docs/isa-spec.md; the executable
// reference is sw/golden/kanrv_golden/kanrv_isa.py. The unit itself is
// kanrv_model.h, shared with the RTL testbench.

#include "decode_macros.h"
#include "extension.h"
#include "processor.h"

#include "kanrv_model.h"

namespace {

constexpr uint32_t OPC = 0x0B;  // custom-0
kanrv::unit_t g_unit;

reg_t exec(processor_t *p, insn_t insn, reg_t pc) {
  auto &st = *p->get_state();
  const int32_t a = static_cast<int32_t>(st.XPR[insn.rs1()]);
  const int32_t b = static_cast<int32_t>(st.XPR[insn.rs2()]);
  int32_t r = 0;
  switch (insn.rm()) {  // funct3
    case 0: g_unit.wtab(static_cast<uint32_t>(a), b); return pc + 4;
    case 1: r = g_unit.bas_op(a, static_cast<uint32_t>(b)); break;
    case 2: r = g_unit.edge_op(a, static_cast<uint32_t>(b)); break;
    case 3: r = g_unit.node_op(a, static_cast<uint32_t>(b)); break;
    default: throw trap_illegal_instruction(insn.bits());
  }
  st.XPR.write(insn.rd(), sreg_t(r));
  return pc + 4;
}

struct : public arg_t {
  std::string to_string(insn_t i) const { return xpr_name[i.rd()]; }
} a_rd;
struct : public arg_t {
  std::string to_string(insn_t i) const { return xpr_name[i.rs1()]; }
} a_rs1;
struct : public arg_t {
  std::string to_string(insn_t i) const { return xpr_name[i.rs2()]; }
} a_rs2;

class kanrv_t : public extension_t {
 public:
  const char *name() const override { return "kanrv"; }
  void reset(processor_t &) override { g_unit.reset(); }

  std::vector<insn_desc_t> get_instructions(const processor_t &) override {
    std::vector<insn_desc_t> v;
    for (uint32_t f3 = 0; f3 < 4; f3++) {
      // match funct7 = 0, funct3 = f3, opcode = custom-0
      v.push_back({OPC | (f3 << 12), 0xFE00707F, exec, exec, exec, exec,
                   exec, exec, exec, exec});
    }
    return v;
  }

  std::vector<disasm_insn_t *> get_disasms(const processor_t *) override {
    return {
        new disasm_insn_t("kan.wtab", OPC | (0 << 12), 0xFE00707F, {&a_rs1, &a_rs2}),
        new disasm_insn_t("kan.bas", OPC | (1 << 12), 0xFE00707F, {&a_rd, &a_rs1, &a_rs2}),
        new disasm_insn_t("kan.edge", OPC | (2 << 12), 0xFE00707F, {&a_rd, &a_rs1, &a_rs2}),
        new disasm_insn_t("kan.node", OPC | (3 << 12), 0xFE00707F, {&a_rd, &a_rs1, &a_rs2}),
    };
  }
};

}  // namespace

REGISTER_EXTENSION(kanrv, []() { static kanrv_t ext; return &ext; })
