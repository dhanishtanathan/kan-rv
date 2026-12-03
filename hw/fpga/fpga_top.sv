// Synthesis top for the FPGA resource and timing comparison.
//
// KANFU = 0: the cv32e40x core alone, X-IF tied off.
// KANFU = 1: the same core with the KAN-RV functional unit on the X-IF.
//
// The OBI instruction and data ports are top-level ports. The design is
// synthesized out of context, so no I/O buffers are inserted and the
// utilization report covers only the core (and FU).

module fpga_top #(
    parameter bit KANFU = 1'b0
) (
    input  logic        clk_i,
    input  logic        rst_ni,

    output logic        instr_req_o,
    input  logic        instr_gnt_i,
    input  logic        instr_rvalid_i,
    output logic [31:0] instr_addr_o,
    input  logic [31:0] instr_rdata_i,

    output logic        data_req_o,
    input  logic        data_gnt_i,
    input  logic        data_rvalid_i,
    output logic [31:0] data_addr_o,
    output logic [ 3:0] data_be_o,
    output logic        data_we_o,
    output logic [31:0] data_wdata_o,
    input  logic [31:0] data_rdata_i,

    input  logic [63:0] time_i,
    output logic        core_sleep_o
);

  cv32e40x_if_xif xif_if ();

  if (KANFU) begin : g_kanfu
    kanfu_xif kanfu_i (
        .clk_i            (clk_i),
        .rst_ni           (rst_ni),
        .xif_compressed_if(xif_if.coproc_compressed),
        .xif_issue_if     (xif_if.coproc_issue),
        .xif_commit_if    (xif_if.coproc_commit),
        .xif_mem_if       (xif_if.coproc_mem),
        .xif_mem_result_if(xif_if.coproc_mem_result),
        .xif_result_if    (xif_if.coproc_result)
    );
  end else begin : g_no_xif
    assign xif_if.compressed_ready = 1'b0;
    assign xif_if.compressed_resp  = '0;
    assign xif_if.issue_ready      = 1'b0;
    assign xif_if.issue_resp       = '0;
    assign xif_if.mem_valid        = 1'b0;
    assign xif_if.mem_req          = '0;
    assign xif_if.result_valid     = 1'b0;
    assign xif_if.result           = '0;
  end

  cv32e40x_core #(
      .X_EXT(KANFU)
  ) core_i (
      .clk_i              (clk_i),
      .rst_ni             (rst_ni),
      .scan_cg_en_i       (1'b0),
      .boot_addr_i        (32'h8000_0000),
      .dm_exception_addr_i(32'h0),
      .dm_halt_addr_i     (32'h0),
      .mhartid_i          (32'h0),
      .mimpid_patch_i     (4'h0),
      .mtvec_addr_i       (32'h8000_0000),

      .instr_req_o    (instr_req_o),
      .instr_gnt_i    (instr_gnt_i),
      .instr_rvalid_i (instr_rvalid_i),
      .instr_addr_o   (instr_addr_o),
      .instr_memtype_o(),
      .instr_prot_o   (),
      .instr_dbg_o    (),
      .instr_rdata_i  (instr_rdata_i),
      .instr_err_i    (1'b0),

      .data_req_o    (data_req_o),
      .data_gnt_i    (data_gnt_i),
      .data_rvalid_i (data_rvalid_i),
      .data_addr_o   (data_addr_o),
      .data_be_o     (data_be_o),
      .data_we_o     (data_we_o),
      .data_wdata_o  (data_wdata_o),
      .data_memtype_o(),
      .data_prot_o   (),
      .data_dbg_o    (),
      .data_atop_o   (),
      .data_rdata_i  (data_rdata_i),
      .data_err_i    (1'b0),
      .data_exokay_i (1'b0),

      .mcycle_o(),
      .time_i  (time_i),

      .xif_compressed_if(xif_if.cpu_compressed),
      .xif_issue_if     (xif_if.cpu_issue),
      .xif_commit_if    (xif_if.cpu_commit),
      .xif_mem_if       (xif_if.cpu_mem),
      .xif_mem_result_if(xif_if.cpu_mem_result),
      .xif_result_if    (xif_if.cpu_result),

      .irq_i   (32'h0),
      .wu_wfe_i(1'b0),

      .clic_irq_i      (1'b0),
      .clic_irq_id_i   ('0),
      .clic_irq_level_i('0),
      .clic_irq_priv_i ('0),
      .clic_irq_shv_i  (1'b0),

      .fencei_flush_req_o(),
      .fencei_flush_ack_i(1'b1),

      .debug_req_i      (1'b0),
      .debug_havereset_o(),
      .debug_running_o  (),
      .debug_halted_o   (),
      .debug_pc_valid_o (),
      .debug_pc_o       (),

      .fetch_enable_i(1'b1),
      .core_sleep_o  (core_sleep_o)
  );

endmodule
