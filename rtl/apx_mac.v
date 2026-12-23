// SIMD multiply-accumulate with run-time selectable precision.
//
//   accept -> [S1 operands, level] -> multipliers -> [S2 products] -> accumulate -> [out]
//
// LANES independent dot products advance in lock step and share one precision controller,
// so the controller's area and power are paid once rather than once per multiplier.
//
// Sampled operations stay in S1 for a second, exact pass; in_ready drops for that cycle.
// The error is measured on one lane, a different one for each sample.
module apx_mac #(
    parameter LANES = 4,
    parameter EW    = 16                     // error/budget width, in units of 16 product LSBs
) (
    input  wire                  clk,
    input  wire                  rst_n,
    // configuration, quasi-static
    input  wire                  force_exact,    // global override
    input  wire [5:0]            cfg_max_level,  // {class3, class2, class1}
    input  wire [3*EW-1:0]       cfg_budget,     // {class3, class2, class1}
    input  wire [2:0]            cfg_sample,     // sampling slot every 2^(4+cfg_sample) ops
    // operand stream
    input  wire                  in_valid,
    output wire                  in_ready,
    input  wire [16*LANES-1:0]   in_a,           // signed 16-bit per lane
    input  wire [16*LANES-1:0]   in_b,
    input  wire [1:0]            in_crit,        // 0 = critical, always exact
    input  wire                  in_last,        // last term of these dot products
    // result
    output reg                   out_valid,
    output reg  [40*LANES-1:0]   out_acc,        // signed 40-bit per lane
    output reg                   out_exact,      // every term was computed exactly
    // observation
    output wire [5:0]            stat_level,
    output reg                   stat_err_valid,
    output reg  [EW-1:0]         stat_err
);
    // ---- S1: operands and precision ---------------------------------------------------
    reg                 s1_v, s1_first, s1_rep, s1_last, s1_exact;
    reg  [2:0]          s1_keep;
    reg  [16*LANES-1:0] s1_a, s1_b;

    wire       op_sample;
    wire [1:0] op_level;
    wire       replay = s1_v && s1_first;        // S1 holds pass 1 of a sampled operation
    assign     in_ready = !replay;
    wire       fire   = in_valid && in_ready;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            s1_v <= 1'b0; s1_first <= 1'b0; s1_rep <= 1'b0; s1_last <= 1'b0;
            s1_exact <= 1'b1; s1_keep <= 3'b111;
            s1_a <= 0; s1_b <= 0;
        end else if (replay) begin
            s1_first <= 1'b0; s1_rep <= 1'b1; s1_keep <= 3'b111; s1_exact <= 1'b1;
        end else begin
            s1_v <= fire; s1_first <= fire && op_sample; s1_rep <= 1'b0;
            if (fire) begin
                s1_a <= in_a; s1_b <= in_b; s1_last <= in_last;
                s1_keep  <= {op_level < 2'd3, op_level < 2'd2, op_level < 2'd1};
                s1_exact <= op_level == 2'd0;
            end
        end

    // ---- S2 control -------------------------------------------------------------------
    reg  s2_v, s2_first, s2_rep, s2_last, s2_exact, all_exact;
    wire commit = s2_v && !s2_first;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            s2_v <= 1'b0; s2_first <= 1'b0; s2_rep <= 1'b0; s2_last <= 1'b0; s2_exact <= 1'b1;
            all_exact <= 1'b1; out_valid <= 1'b0; out_exact <= 1'b1;
        end else begin
            s2_v <= s1_v; s2_first <= s1_first; s2_rep <= s1_rep;
            if (s1_v) begin s2_last <= s1_last; s2_exact <= s1_exact; end
            out_valid <= commit && s2_last;
            if (commit) begin
                all_exact <= s2_last || (all_exact && s2_exact);
                if (s2_last) out_exact <= all_exact && s2_exact;
            end
        end

    // ---- lanes ------------------------------------------------------------------------
    // Errors stay below 2^20, so product bits [20:4] carry the whole difference between two
    // passes to within one unit of 16 LSBs. That is far finer than any useful budget.
    wire [(EW+1)*LANES-1:0] window;
    genvar g;
    generate
        for (g = 0; g < LANES; g = g + 1) begin : g_lane
            wire signed [15:0] a = s1_a[16*g +: 16];
            wire signed [15:0] b = s1_b[16*g +: 16];
            wire signed [31:0] prod;
            apx_mult u_mult (.a(a), .b(b), .keep(s1_keep), .p(prod));
            // The compensation constant is wrong for a zero operand, so zero stays zero.
            wire               zero = a == 16'd0 || b == 16'd0;
            reg  signed [31:0] p;
            reg  signed [39:0] acc;
            wire signed [39:0] acc_n = acc + {{8{p[31]}}, p};
            assign window[(EW+1)*g +: EW+1] = p[4 +: EW+1];
            always @(posedge clk or negedge rst_n)
                if (!rst_n) begin
                    p <= 32'd0; acc <= 40'd0; out_acc[40*g +: 40] <= 40'd0;
                end else begin
                    if (s1_v) p <= zero ? 32'd0 : prod;
                    if (commit) begin
                        acc <= s2_last ? 40'd0 : acc_n;
                        if (s2_last) out_acc[40*g +: 40] <= acc_n;
                    end
                end
        end
    endgenerate

    // ---- error measurement ------------------------------------------------------------
    localparam LW = (LANES > 1) ? $clog2(LANES) : 1;
    reg  [LW-1:0] lane;
    reg  [EW:0]   first;
    wire [EW:0]   seen = window[(EW+1)*lane +: EW+1];
    wire [EW:0]   diff = seen - first;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            lane <= 0; first <= 0; stat_err_valid <= 1'b0; stat_err <= 0;
        end else begin
            stat_err_valid <= s2_v && s2_rep;
            if (s2_v && s2_first) first <= seen;
            if (s2_v && s2_rep) begin
                stat_err <= diff[EW] ? ~diff[EW-1:0] + 1'b1 : diff[EW-1:0];
                lane     <= (lane == LANES-1) ? 0 : lane + 1'b1;
            end
        end

    apx_ctrl #(.EW(EW)) u_ctrl (
        .clk(clk), .rst_n(rst_n), .force_exact(force_exact),
        .cfg_max_level(cfg_max_level), .cfg_budget(cfg_budget), .cfg_sample(cfg_sample),
        .op_fire(fire), .op_crit(in_crit), .op_level(op_level), .op_sample(op_sample),
        .err_valid(stat_err_valid), .err_abs(stat_err), .level_o(stat_level));
endmodule
