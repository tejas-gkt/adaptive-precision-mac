// Signed W x W multiplier whose low product columns can be switched off at run time.
//
// Partial products are Baugh-Wooley, so there is no sign extension to gate. `keep` is a
// thermometer code over three groups of low columns:
//     keep[0] -> columns [0,  K1)     keep[1] -> columns [K1, K2)     keep[2] -> [K2, K3)
// Clearing a group forces its partial products to 0, so the adders below them stop
// toggling. A constant equal to the mean of the dropped columns is added back.
//
// GATED=0 builds the same tree without gating or compensation. It is the baseline for
// every overhead and saving quoted in the README.
module apx_mult #(
    parameter W     = 16,
    parameter K1    = 8,
    parameter K2    = 12,
    parameter K3    = 16,       // must be <= W
    parameter GATED = 1
) (
    input  wire signed [W-1:0]   a,
    input  wire signed [W-1:0]   b,
    input  wire        [2:0]     keep,
    output wire signed [2*W-1:0] p
);
    localparam P    = 2 * W;
    localparam ROWS = W + 2;                 // W partial products, BW constant, compensation

    // Rows left after `l` levels of 3:2 compression.
    function integer rows_at(input integer l);
        integer k, n;
        begin
            n = ROWS;
            for (k = 0; k < l; k = k + 1) n = 2 * (n / 3) + (n % 3);
            rows_at = n;
        end
    endfunction

    function integer levels(input integer dummy);
        integer n;
        begin
            n = ROWS; levels = 0;
            while (n > 2) begin n = 2 * (n / 3) + (n % 3); levels = levels + 1; end
        end
    endfunction

    // Mean value of the partial products in columns [0,k) for uniform random operands.
    // An AND of two random bits is 1 with probability 1/4, an inverted one with 3/4.
    function [P-1:0] mean_below(input integer k);
        integer i, j;
        reg [P+1:0] four_x;
        begin
            four_x = 0;
            for (i = 0; i < W; i = i + 1)
                for (j = 0; j < W; j = j + 1)
                    if (i + j < k)
                        four_x = four_x + ((((i == W-1) != (j == W-1)) ? 3 : 1) << (i + j));
            mean_below = four_x >> 2;
        end
    endfunction

    localparam LEVELS = levels(0);
    localparam [P-1:0] BW_CONST = ({{(P-1){1'b0}}, 1'b1} << W) | ({{(P-1){1'b0}}, 1'b1} << (P-1));
    localparam [P-1:0] C1 = mean_below(K1);
    localparam [P-1:0] C2 = mean_below(K2);
    localparam [P-1:0] C3 = mean_below(K3);

    // t holds every tree level: level l, row r at t[(l*ROWS + r)*P +: P]
    wire [(LEVELS+1)*ROWS*P-1:0] t;

    genvar i, j, l, r;
    generate
        for (i = 0; i < W; i = i + 1) begin : g_row
            for (j = 0; j < P; j = j + 1) begin : g_col
                if (j < i || j >= i + W) begin : g_z
                    assign t[i*P + j] = 1'b0;
                end else begin : g_pp
                    wire raw = (a[j-i] & b[i]) ^ ((i == W-1) != (j-i == W-1));
                    if      (GATED && j < K1) assign t[i*P + j] = raw & keep[0];
                    else if (GATED && j < K2) assign t[i*P + j] = raw & keep[1];
                    else if (GATED && j < K3) assign t[i*P + j] = raw & keep[2];
                    else                      assign t[i*P + j] = raw;
                end
            end
        end

        assign t[W*P +: P]     = BW_CONST;
        assign t[(W+1)*P +: P] = !GATED   ? {P{1'b0}} :
                                 !keep[2] ? C3 :
                                 !keep[1] ? C2 :
                                 !keep[0] ? C1 : {P{1'b0}};

        for (l = 0; l < LEVELS; l = l + 1) begin : g_lvl
            localparam N = rows_at(l);
            for (r = 0; r < ROWS; r = r + 1) begin : g_r
                if (r < N/3) begin : g_csa
                    wire [P-1:0] x = t[(l*ROWS + 3*r    )*P +: P];
                    wire [P-1:0] y = t[(l*ROWS + 3*r + 1)*P +: P];
                    wire [P-1:0] z = t[(l*ROWS + 3*r + 2)*P +: P];
                    wire [P-1:0] c = (x & y) | (x & z) | (y & z);
                    assign t[((l+1)*ROWS + 2*r    )*P +: P] = x ^ y ^ z;
                    assign t[((l+1)*ROWS + 2*r + 1)*P +: P] = {c[P-2:0], 1'b0};
                end
                if (r < N%3) begin : g_pass
                    assign t[((l+1)*ROWS + 2*(N/3) + r)*P +: P] = t[(l*ROWS + 3*(N/3) + r)*P +: P];
                end
                if (r >= rows_at(l+1)) begin : g_unused
                    assign t[((l+1)*ROWS + r)*P +: P] = {P{1'b0}};
                end
            end
        end
    endgenerate

    assign p = t[LEVELS*ROWS*P +: P] + t[(LEVELS*ROWS + 1)*P +: P];
endmodule
