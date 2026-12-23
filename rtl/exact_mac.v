// Baseline: the same SIMD pipeline, always exact, with no gating, controller or monitor.
// USE_STAR=1 lets the synthesis tool choose the multiplier (`a * b`), as a check that the
// hand-built tree is a fair baseline.
module exact_mac #(
    parameter LANES    = 4,
    parameter USE_STAR = 0
) (
    input  wire                clk,
    input  wire                rst_n,
    input  wire                in_valid,
    output wire                in_ready,
    input  wire [16*LANES-1:0] in_a,
    input  wire [16*LANES-1:0] in_b,
    input  wire                in_last,
    output reg                 out_valid,
    output reg  [40*LANES-1:0] out_acc
);
    reg                 s1_v, s1_last, s2_v, s2_last;
    reg  [16*LANES-1:0] s1_a, s1_b;
    assign in_ready = 1'b1;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            s1_v <= 1'b0; s1_last <= 1'b0; s1_a <= 0; s1_b <= 0;
            s2_v <= 1'b0; s2_last <= 1'b0; out_valid <= 1'b0;
        end else begin
            s1_v <= in_valid;
            if (in_valid) begin s1_a <= in_a; s1_b <= in_b; s1_last <= in_last; end
            s2_v <= s1_v;
            if (s1_v) s2_last <= s1_last;
            out_valid <= s2_v && s2_last;
        end

    genvar g;
    generate
        for (g = 0; g < LANES; g = g + 1) begin : g_lane
            wire signed [15:0] a = s1_a[16*g +: 16];
            wire signed [15:0] b = s1_b[16*g +: 16];
            wire signed [31:0] prod;
            if (USE_STAR) begin : g_star
                assign prod = a * b;
            end else begin : g_tree
                apx_mult #(.GATED(0)) u_mult (.a(a), .b(b), .keep(3'b111), .p(prod));
            end
            reg  signed [31:0] p;
            reg  signed [39:0] acc;
            wire signed [39:0] acc_n = acc + {{8{p[31]}}, p};
            always @(posedge clk or negedge rst_n)
                if (!rst_n) begin
                    p <= 32'd0; acc <= 40'd0; out_acc[40*g +: 40] <= 40'd0;
                end else begin
                    if (s1_v) p <= prod;
                    if (s2_v) begin
                        acc <= s2_last ? 40'd0 : acc_n;
                        if (s2_last) out_acc[40*g +: 40] <= acc_n;
                    end
                end
        end
    endgenerate
endmodule
