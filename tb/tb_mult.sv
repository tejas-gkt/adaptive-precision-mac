// apx_mult against a bit-level reference model.
//  * W=8:  every operand pair at every level (4 x 65,536)
//  * W=16: corner operands crossed, then random pairs, at every level
// The reference recomputes the product minus the dropped partial products, without
// sharing any code with the RTL.
`timescale 1ns/1ps
module tb_mult;
    reg  signed [7:0]  a8, b8;   wire signed [15:0] p8;
    reg  signed [15:0] a16, b16; wire signed [31:0] p16, p16b;
    reg  [2:0] keep;
    apx_mult #(.W(8), .K1(4), .K2(6), .K3(8)) d8 (.a(a8), .b(b8), .keep(keep), .p(p8));
    apx_mult d16 (.a(a16), .b(b16), .keep(keep), .p(p16));
    apx_mult #(.GATED(0)) d16b (.a(a16), .b(b16), .keep(keep), .p(p16b));

    integer errors = 0, checks = 0;

    // exact product - dropped partial products + mean of dropped partial products
    function automatic longint model(input longint a, input longint b, input int w, input int k);
        longint p, four_mean; int i, j; bit pp, inv;
        p = a * b; four_mean = 0;
        for (i = 0; i < w; i++) for (j = 0; j < w; j++) if (i + j < k) begin
            inv = (i == w-1) != (j == w-1);
            pp  = (a[j] & b[i]) ^ inv;
            p  -= longint'(pp) << (i + j);
            four_mean += (inv ? 64'sd3 : 64'sd1) << (i + j);
        end
        return p + (four_mean >> 2);
    endfunction

    reg [15:0] corner [0:7];
    integer l, x, y, k8, k16;
    initial begin
        corner[0]=0; corner[1]=1; corner[2]=16'hFFFF; corner[3]=16'h7FFF;
        corner[4]=16'h8000; corner[5]=16'h8001; corner[6]=16'h5555; corner[7]=16'hAAAA;
        for (l = 0; l < 4; l++) begin
            keep = {l < 3, l < 2, l < 1};
            k8  = l == 0 ? 0 : 2 + 2*l;      // 4, 6, 8
            k16 = l == 0 ? 0 : 4 + 4*l;      // 8, 12, 16
            for (x = 0; x < 256; x++) for (y = 0; y < 256; y++) begin
                a8 = x; b8 = y; #1; checks++;
                if (p8 !== 16'(model(a8, b8, 8, k8))) errors++;
            end
            for (x = 0; x < 20064; x++) begin
                if (x < 64) begin a16 = corner[x % 8]; b16 = corner[x / 8]; end
                else        begin a16 = $urandom;      b16 = $urandom;      end
                #1; checks++;
                if (p16 !== 32'(model(a16, b16, 16, k16))) errors++;
                if (p16b !== a16 * b16) errors++;
            end
        end
        if (errors == 0) $display("PASS tb_mult: %0d checks", checks);
        else             $display("FAIL tb_mult: %0d errors in %0d checks", errors, checks);
        $finish;
    end
endmodule
