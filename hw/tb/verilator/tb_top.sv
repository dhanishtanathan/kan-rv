// Phase-0 Verilator testbench for cv32e40x (CP-0.2).
//
// Instantiates the unmodified core with a 4 MB single-cycle OBI RAM at
// 0x8000_0000 and a two-register MMIO console:
//   0x1000_0000  putchar (write low byte)
//   0x1000_0008  exit    (bit31 = done, [15:0] = exit code)
// The device map matches sw/common/console_mmio.c.
//
// KANFU = 1 attaches the KAN-RV functional unit (hw/kanfu) through the
// CORE-V-XIF; KANFU = 0 is the unmodified core with the interface tied off.
//
// OBI model: gnt combinational with req, rvalid registered one cycle after
// accept, responses in order — the simplest legal OBI slave. This TB is the
// integration point where the KAN FU (Phase 5) will later be co-simulated,
// so it stays deliberately minimal and readable.

module tb_top #(
    parameter bit KANFU = 1'b0
) (
    input  logic        clk_i,
    input  logic        rst_ni,
    output logic        done_o,
    output logic [31:0] exit_code_o
);

  localparam logic [31:0] RamBase = 32'h8000_0000;
  localparam int unsigned RamWords = 1 << 20;  // 4 MB

  logic [31:0] mem[0:RamWords-1];

  // instruction OBI
  logic        instr_req;
  logic        instr_gnt;
  logic        instr_rvalid;
  logic [31:0] instr_addr;
  logic [31:0] instr_rdata;

  // data OBI
  logic        data_req;
  logic        data_gnt;
  logic        data_rvalid;
  logic        data_we;
  logic [ 3:0] data_be;
  logic [31:0] data_addr;
  logic [31:0] data_wdata;
  logic [31:0] data_rdata;

  logic [63:0] cycle_q;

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
      .boot_addr_i        (RamBase),
      .dm_exception_addr_i(32'h0),
      .dm_halt_addr_i     (32'h0),
      .mhartid_i          (32'h0),
      .mimpid_patch_i     (4'h0),
      .mtvec_addr_i       (RamBase),

      .instr_req_o    (instr_req),
      .instr_gnt_i    (instr_gnt),
      .instr_rvalid_i (instr_rvalid),
      .instr_addr_o   (instr_addr),
      .instr_memtype_o(),
      .instr_prot_o   (),
      .instr_dbg_o    (),
      .instr_rdata_i  (instr_rdata),
      .instr_err_i    (1'b0),

      .data_req_o    (data_req),
      .data_gnt_i    (data_gnt),
      .data_rvalid_i (data_rvalid),
      .data_addr_o   (data_addr),
      .data_be_o     (data_be),
      .data_we_o     (data_we),
      .data_wdata_o  (data_wdata),
      .data_memtype_o(),
      .data_prot_o   (),
      .data_dbg_o    (),
      .data_atop_o   (),
      .data_rdata_i  (data_rdata),
      .data_err_i    (1'b0),
      .data_exokay_i (1'b0),

      .mcycle_o(),
      .time_i  (cycle_q),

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
      .core_sleep_o  ()
  );

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) cycle_q <= '0;
    else cycle_q <= cycle_q + 64'd1;
  end

  // ---- instruction port: read-only RAM, 1-cycle latency ----
  assign instr_gnt = instr_req;
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      instr_rvalid <= 1'b0;
      instr_rdata  <= '0;
    end else begin
      instr_rvalid <= instr_req;
      instr_rdata  <= mem[instr_addr[21:2]];
    end
  end

  // ---- data port: RAM + MMIO console, 1-cycle latency ----
  assign data_gnt = data_req;
  wire ram_sel = (data_addr[31:22] == RamBase[31:22]);

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      data_rvalid <= 1'b0;
      data_rdata  <= '0;
      done_o      <= 1'b0;
      exit_code_o <= '0;
    end else begin
      data_rvalid <= data_req;
      data_rdata  <= ram_sel ? mem[data_addr[21:2]] : 32'h0;
      if (data_req && data_we) begin
        if (ram_sel) begin
          if (data_be[0]) mem[data_addr[21:2]][7:0] <= data_wdata[7:0];
          if (data_be[1]) mem[data_addr[21:2]][15:8] <= data_wdata[15:8];
          if (data_be[2]) mem[data_addr[21:2]][23:16] <= data_wdata[23:16];
          if (data_be[3]) mem[data_addr[21:2]][31:24] <= data_wdata[31:24];
        end else if (data_addr == 32'h1000_0000) begin
          $write("%c", data_wdata[7:0]);
          $fflush();
        end else if (data_addr == 32'h1000_0008) begin
          done_o      <= 1'b1;
          exit_code_o <= data_wdata;
        end
      end
    end
  end

  // ---- firmware load ----
  initial begin
    string fw;
    for (int i = 0; i < RamWords; i++) mem[i] = '0;
    if ($value$plusargs("firmware=%s", fw)) begin
      $readmemh(fw, mem);
      $display("[tb] loaded firmware: %s", fw);
    end else begin
      $display("[tb] ERROR: no +firmware=<hex> argument");
      $finish;
    end
  end

endmodule
