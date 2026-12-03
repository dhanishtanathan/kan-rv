// CORE-V-XIF adapter for the KAN-RV functional unit.
//
// Accepts custom-0 R-type instructions with funct7 = 0 and funct3 < 4
// (kan.wtab / kan.bas / kan.edge / kan.node) and rejects everything else,
// which makes the core raise an illegal-instruction exception for it.
//
// One instruction is in flight at a time: issue -> wait for commit ->
// execute on the FU -> result. A killed instruction is dropped without
// touching FU state. Every committed instruction gets a result transaction
// (cv32e40x waits in WB for one); kan.wtab returns it with we = 0.
// Memory and compressed interfaces are not used.

module kanfu_xif #(
    parameter int VAL_F = 16,
    parameter int BAS_F = 14,
    parameter int REC_F = 28
) (
    input logic clk_i,
    input logic rst_ni,

    cv32e40x_if_xif.coproc_compressed xif_compressed_if,
    cv32e40x_if_xif.coproc_issue      xif_issue_if,
    cv32e40x_if_xif.coproc_commit     xif_commit_if,
    cv32e40x_if_xif.coproc_mem        xif_mem_if,
    cv32e40x_if_xif.coproc_mem_result xif_mem_result_if,
    cv32e40x_if_xif.coproc_result     xif_result_if
);

  // unused interfaces
  assign xif_compressed_if.compressed_ready = 1'b1;
  assign xif_compressed_if.compressed_resp  = '0;  // never accept
  assign xif_mem_if.mem_valid = 1'b0;
  assign xif_mem_if.mem_req   = '0;

  // -------------------------------------------------------------------------
  // decode
  // -------------------------------------------------------------------------
  // operands arrive in issue_req.rs, so the rs1/rs2 fields are not decoded
  logic [6:0] opcode, funct7;
  logic [2:0] funct3;
  logic [4:0] rd_field;
  logic       ours;
  assign opcode   = xif_issue_if.issue_req.instr[6:0];
  assign rd_field = xif_issue_if.issue_req.instr[11:7];
  assign funct3   = xif_issue_if.issue_req.instr[14:12];
  assign funct7   = xif_issue_if.issue_req.instr[31:25];
  assign ours     = (opcode == 7'b0001011) && (funct7 == 7'b0) && (funct3 < 3'd4);

  typedef enum logic [1:0] {S_IDLE, S_COMMIT, S_EXEC, S_RESULT} state_e;
  state_e state_q;

  logic [ 3:0] id_q;
  logic [ 1:0] op_q;
  logic [ 4:0] rd_q;
  logic [31:0] rs1_q, rs2_q, data_q;
  logic        fu_req_q;

  // issue: wait for both source operands before taking one of ours
  logic issue_fire;
  assign xif_issue_if.issue_ready =
      (state_q == S_IDLE) && (!ours || (&xif_issue_if.issue_req.rs_valid));
  assign issue_fire = xif_issue_if.issue_valid && xif_issue_if.issue_ready && ours;

  always_comb begin
    xif_issue_if.issue_resp           = '0;
    xif_issue_if.issue_resp.accept    = ours;
    xif_issue_if.issue_resp.writeback = ours && (funct3 != 3'd0);
  end

  // commit for the in-flight id (may coincide with the issue cycle)
  logic [3:0] cur_id;
  logic       commit_hit, commit_ok;
  assign cur_id     = (state_q == S_IDLE) ? xif_issue_if.issue_req.id : id_q;
  assign commit_hit = xif_commit_if.commit_valid && (xif_commit_if.commit.id == cur_id);
  assign commit_ok  = commit_hit && !xif_commit_if.commit.commit_kill;

  // -------------------------------------------------------------------------
  // functional unit
  // -------------------------------------------------------------------------
  logic        fu_req_ready, fu_rsp_valid;
  logic [31:0] fu_rsp_data;

  kanfu #(
      .VAL_F(VAL_F),
      .BAS_F(BAS_F),
      .REC_F(REC_F)
  ) fu_i (
      .clk_i      (clk_i),
      .rst_ni     (rst_ni),
      .req_valid_i(fu_req_q),
      .req_ready_o(fu_req_ready),
      .req_op_i   (op_q),
      .req_rs1_i  (rs1_q),
      .req_rs2_i  (rs2_q),
      .rsp_valid_o(fu_rsp_valid),
      .rsp_ready_i(1'b1),
      .rsp_data_o (fu_rsp_data)
  );

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      state_q  <= S_IDLE;
      id_q     <= '0;
      op_q     <= '0;
      rd_q     <= '0;
      rs1_q    <= '0;
      rs2_q    <= '0;
      data_q   <= '0;
      fu_req_q <= 1'b0;
    end else begin
      unique case (state_q)
        S_IDLE: begin
          if (issue_fire) begin
            id_q  <= xif_issue_if.issue_req.id;
            op_q  <= funct3[1:0];
            rd_q  <= rd_field;
            rs1_q <= xif_issue_if.issue_req.rs[0];
            rs2_q <= xif_issue_if.issue_req.rs[1];
            if (commit_ok) begin
              fu_req_q <= 1'b1;
              state_q  <= S_EXEC;
            end else if (commit_hit) begin
              state_q <= S_IDLE;  // killed in the issue cycle
            end else begin
              state_q <= S_COMMIT;
            end
          end
        end
        S_COMMIT: begin
          if (commit_ok) begin
            fu_req_q <= 1'b1;
            state_q  <= S_EXEC;
          end else if (commit_hit) begin
            state_q <= S_IDLE;  // killed
          end
        end
        S_EXEC: begin
          if (fu_req_q && fu_req_ready) fu_req_q <= 1'b0;
          if (fu_rsp_valid) begin
            data_q  <= fu_rsp_data;
            state_q <= S_RESULT;
          end
        end
        S_RESULT: begin
          if (xif_result_if.result_ready) state_q <= S_IDLE;
        end
        default: state_q <= S_IDLE;
      endcase
    end
  end

  always_comb begin
    xif_result_if.result_valid = (state_q == S_RESULT);
    xif_result_if.result       = '0;
    xif_result_if.result.id    = id_q;
    xif_result_if.result.data  = data_q;
    xif_result_if.result.rd    = rd_q;
    xif_result_if.result.we    = (op_q != 2'd0);
  end

endmodule
