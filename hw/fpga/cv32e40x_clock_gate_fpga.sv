// FPGA implementation of the cv32e40x clock gate: a global clock buffer
// with clock enable instead of the latch-and-AND cell used in simulation.

module cv32e40x_clock_gate #(
    parameter LIB = 0
) (
    input  logic clk_i,
    input  logic en_i,
    input  logic scan_cg_en_i,
    output logic clk_o
);

  BUFGCE bufgce_i (
      .I (clk_i),
      .CE(en_i | scan_cg_en_i),
      .O (clk_o)
  );

endmodule
