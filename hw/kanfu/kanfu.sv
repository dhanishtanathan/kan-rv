// KAN-RV functional unit.
//
// Implements kan.wtab / kan.bas / kan.edge / kan.node (docs/isa-spec.md)
// behind a simple request/response handshake. One request is accepted at a
// time; the response carries the rd value. Results match the reference
// model (toolchain/spike/kanrv_model.h) bit for bit for well-formed tables.
//
// Datapath: one shared signed multiplier (34 x 34 -> 68 bits) feeding a
// round-half-up shifter and an int32 saturator. Tables are synchronous-read
// memories, so FPGA synthesis maps the large ones to block RAM.
//
// op encoding (funct3): 0 wtab, 1 bas, 2 edge, 3 node.

module kanfu #(
    parameter int VAL_F = 16,
    parameter int BAS_F = 14,
    parameter int REC_F = 28
) (
    input  logic        clk_i,
    input  logic        rst_ni,

    input  logic        req_valid_i,
    output logic        req_ready_o,
    input  logic [ 1:0] req_op_i,
    input  logic [31:0] req_rs1_i,
    input  logic [31:0] req_rs2_i,

    output logic        rsp_valid_o,
    input  logic        rsp_ready_i,
    output logic [31:0] rsp_data_o
);

  localparam int K = 3;
  localparam int NK = 12;
  localparam int NC = NK - K - 1;
  localparam int NR = NK - 1;
  localparam int SH = VAL_F - 5;  // SiLU interpolation shift

  localparam int N_KNOT = 32 * NK;
  localparam int N_RECIP = 32 * K * NR;
  localparam int N_COEF = 64 * NC;
  localparam int N_SILU = 513;

  // -------------------------------------------------------------------------
  // helpers
  // -------------------------------------------------------------------------
  function automatic logic signed [31:0] sat32(input logic signed [67:0] v);
    if (v > 68'sd2147483647) return 32'sh7fffffff;
    if (v < -68'sd2147483648) return 32'sh80000000;
    return v[31:0];
  endfunction

  // round-half-up arithmetic shift right by s (1 <= s <= 31)
  function automatic logic signed [67:0] rnd(input logic signed [67:0] v,
                                             input int s);
    logic signed [67:0] half;
    half = 68'sd1 <<< (s - 1);
    return (v + half) >>> s;
  endfunction

  // -------------------------------------------------------------------------
  // table memories (synchronous read)
  // -------------------------------------------------------------------------
  logic signed [31:0] knot_mem [N_KNOT];
  logic signed [31:0] recip_mem[N_RECIP];
  logic signed [31:0] coef_mem [N_COEF];
  logic signed [31:0] silu_mem [N_SILU];
  logic signed [31:0] sb_mem   [64];
  logic signed [31:0] sp_mem   [64];
  logic signed [31:0] nss_mem  [16];
  logic signed [31:0] nsb_mem  [16];
  logic signed [31:0] nds_mem  [16];
  logic signed [31:0] ndb_mem  [16];

  logic [ 8:0] knot_ra;
  logic [10:0] recip_ra;
  logic [ 8:0] coef_ra;
  logic [ 9:0] silu_ra;
  logic [ 5:0] edge_ra;
  logic [ 3:0] node_ra;
  logic signed [31:0] knot_rd, recip_rd, coef_rd, silu_rd, sb_rd, sp_rd;
  logic signed [31:0] nss_rd, nsb_rd, nds_rd, ndb_rd;

  logic        wr_en;
  logic [ 3:0] wr_region;
  logic [11:0] wr_index;
  logic [31:0] wr_data;

  always_ff @(posedge clk_i) begin
    knot_rd  <= knot_mem[knot_ra];
    recip_rd <= recip_mem[recip_ra];
    coef_rd  <= coef_mem[coef_ra];
    silu_rd  <= silu_mem[silu_ra];
    sb_rd    <= sb_mem[edge_ra];
    sp_rd    <= sp_mem[edge_ra];
    nss_rd   <= nss_mem[node_ra];
    nsb_rd   <= nsb_mem[node_ra];
    nds_rd   <= nds_mem[node_ra];
    ndb_rd   <= ndb_mem[node_ra];
    if (wr_en) begin
      unique case (wr_region)
        4'd0: if (wr_index < 12'(N_KNOT)) knot_mem[wr_index[8:0]] <= wr_data;
        4'd1: if (wr_index < 12'(N_RECIP)) recip_mem[wr_index[10:0]] <= wr_data;
        4'd2: if (wr_index < 12'(N_COEF)) coef_mem[wr_index[8:0]] <= wr_data;
        4'd3: if (wr_index < 12'd64) sb_mem[wr_index[5:0]] <= wr_data;
        4'd4: if (wr_index < 12'd64) sp_mem[wr_index[5:0]] <= wr_data;
        4'd5:
        if (wr_index < 12'd64) begin
          unique case (wr_index[1:0])
            2'd0: nss_mem[wr_index[5:2]] <= wr_data;
            2'd1: nsb_mem[wr_index[5:2]] <= wr_data;
            2'd2: nds_mem[wr_index[5:2]] <= wr_data;
            default: ndb_mem[wr_index[5:2]] <= wr_data;
          endcase
        end
        4'd6: if (wr_index < 12'(N_SILU)) silu_mem[wr_index[9:0]] <= wr_data;
        default: ;
      endcase
    end
  end

  // -------------------------------------------------------------------------
  // architectural state latched by kan.bas
  // -------------------------------------------------------------------------
  logic signed [31:0] base_q;
  logic signed [ 4:0] m_q;          // -1 .. 10
  logic signed [31:0] bas_q[K+1];

  // -------------------------------------------------------------------------
  // control
  // -------------------------------------------------------------------------
  typedef enum logic [4:0] {
    S_IDLE,
    S_SILU_LO, S_SILU_HI, S_SILU_MUL,
    S_KNOT, S_MSEL,
    S_TERM_RD, S_TERM_U, S_TERM_C,
    S_EDGE_RD, S_EDGE_MAC, S_EDGE_SB, S_EDGE_SP, S_EDGE_SUM,
    S_NODE_RD, S_NODE_1, S_NODE_2,
    S_RSP
  } state_e;

  state_e state_q;

  logic signed [31:0] x_q;          // rs1
  logic [ 4:0] inp_q;
  logic [ 5:0] edge_q;
  logic [ 3:0] node_q;
  logic [31:0] rsp_q;

  // SiLU
  logic signed [31:0] silu_lo_q;
  logic [ 9:0] silu_idx_q;
  logic [31:0] silu_frac_q;

  // knot register file filled by the interval search
  logic signed [31:0] kreg[NK];
  logic [ 3:0] kcnt_q;              // knot read counter

  // Cox-de Boor term sequencer
  logic [ 3:0] term_q;              // 0..11
  logic signed [33:0] u_q;
  logic signed [33:0] node_acc_q;
  logic signed [31:0] bw_q[K+2];    // working triangle B[0..4], B[4] = 0

  // edge
  logic [ 2:0] tap_q;
  logic [ 2:0] tap_hi_q;
  logic signed [67:0] eacc_q;
  logic signed [31:0] spl_q;
  logic signed [31:0] a1_q;

  // node
  logic signed [31:0] nv_q;

  // static term schedule: level j, triangle position t, side (0=L,1=R),
  // and whether this term completes node t of level j
  function automatic void term_info(input logic [3:0] n, output int j,
                                    output int t, output logic right,
                                    output logic last);
    unique case (n)
      4'd0:  begin j = 1; t = 2; right = 1'b1; last = 1'b1; end
      4'd1:  begin j = 1; t = 3; right = 1'b0; last = 1'b1; end
      4'd2:  begin j = 2; t = 1; right = 1'b1; last = 1'b1; end
      4'd3:  begin j = 2; t = 2; right = 1'b0; last = 1'b0; end
      4'd4:  begin j = 2; t = 2; right = 1'b1; last = 1'b1; end
      4'd5:  begin j = 2; t = 3; right = 1'b0; last = 1'b1; end
      4'd6:  begin j = 3; t = 0; right = 1'b1; last = 1'b1; end
      4'd7:  begin j = 3; t = 1; right = 1'b0; last = 1'b0; end
      4'd8:  begin j = 3; t = 1; right = 1'b1; last = 1'b1; end
      4'd9:  begin j = 3; t = 2; right = 1'b0; last = 1'b0; end
      4'd10: begin j = 3; t = 2; right = 1'b1; last = 1'b1; end
      default: begin j = 3; t = 3; right = 1'b0; last = 1'b1; end
    endcase
  endfunction

  // current term decode
  int   tj, tt;
  logic tright, tlast;
  int   ti;                         // basis index i = m - K + t
  logic tvalid;                     // index guard
  logic [3:0] kidx;                 // knot element index (0..11)
  int   ridx;                       // reciprocal element index
  always_comb begin
    term_info(term_q, tj, tt, tright, tlast);
    ti = int'(m_q) - K + tt;
    if (!tright) begin
      tvalid = (ti >= 0) && (ti + tj <= NK - 1);
      kidx   = 4'(ti);
      ridx   = ti;
    end else begin
      tvalid = (ti + 1 >= 0) && (ti + tj + 1 <= NK - 1);
      kidx   = 4'(ti + tj + 1);
      ridx   = ti + 1;
    end
    if (!tvalid) begin
      kidx = '0;
      ridx = 0;
    end
  end

  // interval search (combinational over the knot registers)
  logic       inr;
  logic [3:0] mcount;
  always_comb begin
    inr = (x_q >= kreg[0]) && (x_q < kreg[NK-1]);
    mcount = '0;
    for (int jj = 1; jj <= NK - 2; jj++) if (x_q >= kreg[jj]) mcount = mcount + 4'd1;
  end

  // shared multiplier
  logic signed [33:0] mul_a, mul_b;
  logic signed [67:0] mul_p;
  assign mul_p = mul_a * mul_b;

  always_comb begin
    mul_a = '0;
    mul_b = '0;
    unique case (state_q)
      S_SILU_MUL: begin
        mul_a = 34'(silu_rd) - 34'(silu_lo_q);
        mul_b = 34'(silu_frac_q);
      end
      S_TERM_U: begin
        mul_a = tright ? (34'(kreg[kidx]) - 34'(x_q)) : (34'(x_q) - 34'(kreg[kidx]));
        mul_b = 34'(recip_rd);
      end
      S_TERM_C: begin
        mul_a = u_q;
        mul_b = tright ? 34'(bw_q[tt+1]) : 34'(bw_q[tt]);
      end
      S_EDGE_SUM: begin
        mul_a = 34'(bas_q[int'(tap_q) - int'(m_q) + K]);
        mul_b = 34'(coef_rd);
      end
      S_EDGE_SB: begin
        mul_a = 34'(sb_rd);
        mul_b = 34'(base_q);
      end
      S_EDGE_SP: begin
        mul_a = 34'(sp_rd);
        mul_b = 34'(spl_q);
      end
      S_NODE_1: begin
        mul_a = 34'(nss_rd);
        mul_b = 34'(x_q);
      end
      S_NODE_2: begin
        mul_a = 34'(nds_rd);
        mul_b = 34'(nv_q);
      end
      default: ;
    endcase
  end

  // combinational results consumed by the sequencer
  logic signed [33:0] term_acc;
  logic signed [31:0] edge_a;
  always_comb begin
    term_acc = node_acc_q + (tvalid ? 34'(rnd(mul_p, BAS_F)) : 34'sd0);
    edge_a   = sat32(68'(a1_q) + 68'(sat32(rnd(mul_p, VAL_F))));
  end

  // memory read addresses
  logic [2:0] tap_lo;
  always_comb begin
    tap_lo = (m_q > 5'sd3) ? 3'(m_q - 5'sd3) : 3'd0;
  end

  always_comb begin
    knot_ra  = 9'(int'(inp_q) * NK + int'(kcnt_q));
    recip_ra = 11'((int'(inp_q) * K + tj - 1) * NR + ridx);
    coef_ra  = 9'(int'(edge_q) * NC + int'(tap_q));
    edge_ra  = edge_q;
    node_ra  = node_q;
    silu_ra  = (state_q == S_SILU_LO || state_q == S_SILU_HI) ? (silu_idx_q + 10'd1)
                                                              : silu_idx_q;
    if (state_q == S_IDLE) begin
      // look-ahead for the first read of each instruction
      knot_ra = 9'(int'(req_rs2_i[4:0]) * NK);
      edge_ra = req_rs2_i[5:0];
      node_ra = req_rs2_i[3:0];
      silu_ra = silu_index(req_rs1_i);
    end
  end

  function automatic logic [9:0] silu_index(input logic signed [31:0] x);
    logic signed [31:0] pos;
    pos = x + (32'sd8 <<< VAL_F);
    if (x >= (32'sd8 <<< VAL_F) || x < -(32'sd8 <<< VAL_F)) return 10'd0;
    return 10'(pos >>> SH);
  endfunction

  assign req_ready_o = (state_q == S_IDLE);
  assign rsp_valid_o = (state_q == S_RSP);
  assign rsp_data_o  = rsp_q;

  assign wr_en     = (state_q == S_IDLE) && req_valid_i && (req_op_i == 2'd0);
  assign wr_region = req_rs1_i[15:12];
  assign wr_index  = req_rs1_i[11:0];
  assign wr_data   = req_rs2_i;

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      state_q    <= S_IDLE;
      x_q        <= '0;
      inp_q      <= '0;
      edge_q     <= '0;
      node_q     <= '0;
      rsp_q      <= '0;
      base_q     <= '0;
      m_q        <= -5'sd1;
      silu_lo_q  <= '0;
      silu_idx_q <= '0;
      silu_frac_q <= '0;
      kcnt_q     <= '0;
      term_q     <= '0;
      u_q        <= '0;
      node_acc_q <= '0;
      tap_q      <= '0;
      tap_hi_q   <= '0;
      eacc_q     <= '0;
      spl_q      <= '0;
      a1_q       <= '0;
      nv_q       <= '0;
      for (int q = 0; q <= K; q++) bas_q[q] <= '0;
      for (int q = 0; q <= K + 1; q++) bw_q[q] <= '0;
      for (int q = 0; q < NK; q++) kreg[q] <= '0;
    end else begin
      unique case (state_q)
        // -------------------------------------------------------------------
        S_IDLE: begin
          if (req_valid_i) begin
            x_q    <= req_rs1_i;
            inp_q  <= req_rs2_i[4:0];
            edge_q <= req_rs2_i[5:0];
            node_q <= req_rs2_i[3:0];
            unique case (req_op_i)
              2'd0: begin
                rsp_q   <= '0;
                state_q <= S_RSP;
              end
              2'd1: begin
                silu_idx_q  <= silu_index(req_rs1_i);
                silu_frac_q <= 32'((req_rs1_i + (32'sd8 <<< VAL_F)) &
                                   ((32'sd1 <<< SH) - 32'sd1));
                kcnt_q      <= 4'd1;  // knot 0 read is already in flight
                state_q     <= S_SILU_LO;
              end
              2'd2: begin
                state_q <= S_EDGE_RD;
              end
              default: begin
                state_q <= S_NODE_RD;
              end
            endcase
          end
        end

        // ---- kan.bas: SiLU -------------------------------------------------
        S_SILU_LO: begin  // silu_rd = LUT[idx]; reading LUT[idx+1]
          silu_lo_q <= silu_rd;
          kreg[0]   <= knot_rd;
          kcnt_q    <= 4'd2;
          state_q   <= S_SILU_HI;
        end
        S_SILU_HI: begin  // silu_rd = LUT[idx+1] next cycle
          kreg[1] <= knot_rd;
          kcnt_q  <= 4'd3;
          state_q <= S_SILU_MUL;
        end
        S_SILU_MUL: begin
          if (x_q >= (32'sd8 <<< VAL_F)) base_q <= x_q;
          else if (x_q < -(32'sd8 <<< VAL_F)) base_q <= '0;
          else base_q <= sat32(68'(silu_lo_q) + rnd(mul_p, SH));
          kreg[2] <= knot_rd;
          kcnt_q  <= 4'd4;
          state_q <= S_KNOT;
        end

        // ---- kan.bas: knot load and interval search ------------------------
        S_KNOT: begin
          kreg[int'(kcnt_q) - 1] <= knot_rd;
          if (kcnt_q == 4'(NK)) state_q <= S_MSEL;
          else kcnt_q <= kcnt_q + 4'd1;
        end
        S_MSEL: begin
          for (int q = 0; q <= K; q++) bas_q[q] <= '0;
          if (!inr) begin
            m_q     <= -5'sd1;
            rsp_q   <= 32'hffffffff;
            state_q <= S_RSP;
          end else begin
            m_q <= 5'(mcount);
            rsp_q <= 32'(mcount);
            for (int q = 0; q <= K + 1; q++) bw_q[q] <= '0;
            bw_q[K] <= 32'sd1 <<< BAS_F;
            term_q <= '0;
            node_acc_q <= '0;
            state_q <= S_TERM_RD;
          end
        end

        // ---- kan.bas: Cox-de Boor triangle, one term at a time ------------
        S_TERM_RD: begin  // reciprocal read in flight
          state_q <= S_TERM_U;
        end
        S_TERM_U: begin
          u_q <= 34'(rnd(mul_p, REC_F - BAS_F));
          state_q <= S_TERM_C;
        end
        S_TERM_C: begin
          if (tlast) begin
            bw_q[tt]   <= term_acc[31:0];
            node_acc_q <= '0;
          end else begin
            node_acc_q <= term_acc;
          end
          if (term_q == 4'd11) begin
            for (int q = 0; q < K; q++) bas_q[q] <= bw_q[q];
            bas_q[K] <= term_acc[31:0];  // last term completes B[3]
            state_q  <= S_RSP;
          end else begin
            term_q  <= term_q + 4'd1;
            state_q <= S_TERM_RD;
          end
        end

        // ---- kan.edge --------------------------------------------------------
        S_EDGE_RD: begin  // sb/sp reads in flight; set up taps
          eacc_q <= '0;
          if (m_q < 0) begin
            spl_q   <= '0;
            state_q <= S_EDGE_SB;
          end else begin
            tap_q    <= tap_lo;
            tap_hi_q <= (m_q < 5'(NC - 1)) ? 3'(m_q) : 3'(NC - 1);
            state_q  <= S_EDGE_MAC;
          end
        end
        S_EDGE_MAC: begin  // coefficient read for tap_q in flight
          state_q <= S_EDGE_SUM;
        end
        S_EDGE_SUM: begin
          eacc_q <= eacc_q + mul_p;
          if (tap_q == tap_hi_q) begin
            spl_q   <= sat32(rnd(eacc_q + mul_p, BAS_F));
            state_q <= S_EDGE_SB;
          end else begin
            tap_q   <= tap_q + 3'd1;
            state_q <= S_EDGE_MAC;
          end
        end
        S_EDGE_SB: begin
          a1_q    <= sat32(rnd(mul_p, VAL_F));
          state_q <= S_EDGE_SP;
        end
        S_EDGE_SP: begin
          rsp_q   <= sat32(68'(x_q) + 68'(edge_a));
          state_q <= S_RSP;
        end

        // ---- kan.node --------------------------------------------------------
        S_NODE_RD: begin  // node parameter reads in flight
          state_q <= S_NODE_1;
        end
        S_NODE_1: begin
          nv_q    <= sat32(rnd(mul_p, VAL_F) + 68'(nsb_rd));
          state_q <= S_NODE_2;
        end
        S_NODE_2: begin
          rsp_q   <= sat32(rnd(mul_p, VAL_F) + 68'(ndb_rd));
          state_q <= S_RSP;
        end

        // -------------------------------------------------------------------
        S_RSP: begin
          if (rsp_ready_i) state_q <= S_IDLE;
        end
        default: state_q <= S_IDLE;
      endcase
    end
  end

endmodule
