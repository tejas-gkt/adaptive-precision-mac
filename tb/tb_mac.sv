// File-driven testbench shared by RTL, gate-level and power runs.
//
// +vec=FILE   one operation per line: <last> <crit> <a: 4 lanes hex> <b: 4 lanes hex>
// +out=FILE   one line per result: <crit> <out_exact> <level at output> <error lane 3..0>
// +max +budget +sample +force   controller configuration (budget is three 16-bit fields)
// +gaps=N     insert idle cycles with probability N/256
// +from=N +vcd=FILE   record activity from operation N onward
// +sample2=N          switch cfg_sample to N when recording starts (fast warm-up, then normal)
//
// The scoreboard recomputes every dot product exactly. It fails if a result flagged exact
// or made only of class-0 terms differs from it. Approximation error is reported, not judged.
`timescale 1ns/1ps
`ifndef PERIOD
 `define PERIOD 8.0
`endif
module tb_mac;
    localparam LANES = 4;
    reg clk = 0, rst_n = 0;
    always #(`PERIOD/2.0) clk = ~clk;

    reg                 force_exact = 0;
    reg  [5:0]          max = 6'b111111;
    reg  [47:0]         budget = 0;
    reg  [2:0]          sample = 0;
    reg                 in_valid = 0, in_last = 0;
    reg  [16*LANES-1:0] in_a = 0, in_b = 0;
    reg  [1:0]          in_crit = 0;
    wire                in_ready, out_valid, out_exact, stat_err_valid;
    wire [40*LANES-1:0] out_acc;
    wire [5:0]          stat_level;
    wire [15:0]         stat_err;

`ifdef EXACT_DUT
    exact_mac dut (.clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_ready(in_ready),
        .in_a(in_a), .in_b(in_b), .in_last(in_last), .out_valid(out_valid), .out_acc(out_acc));
    assign out_exact = 1'b1, stat_level = 6'd0, stat_err_valid = 1'b0, stat_err = 16'd0;
`else
    apx_mac dut (.clk(clk), .rst_n(rst_n), .force_exact(force_exact), .cfg_max_level(max),
        .cfg_budget(budget), .cfg_sample(sample), .in_valid(in_valid), .in_ready(in_ready),
        .in_a(in_a), .in_b(in_b), .in_crit(in_crit), .in_last(in_last), .out_valid(out_valid),
        .out_acc(out_acc), .out_exact(out_exact), .stat_level(stat_level),
        .stat_err_valid(stat_err_valid), .stat_err(stat_err));
`endif
`ifdef SDF
    initial $sdf_annotate(`SDF, dut);
`endif

    // scoreboard: expected results in order
    reg signed [39:0] exp_acc [0:LANES-1];
    reg [40*LANES-1:0] q_acc [0:15];
    reg [1:0]          q_crit [0:15];
    reg                q_crit0 [0:15];
    reg [3:0] wp = 0, rp = 0;
    reg all0 = 1;
    integer fv, fo = 0, r, k, gaps = 0, from = -1, ops = 0, stalls = 0, cycles = 0;
    integer results = 0, errors = 0, op_cycles = 0, ops_rec = 0;
    reg rec = 0, eof = 0, nl;
    reg [1:0] nc;
    reg [63:0] na, nb;
    reg signed [39:0] got, want;
    string s;

    task automatic next_vec;
        r = $fscanf(fv, "%h %h %h %h", nl, nc, na, nb);
        if (r != 4) eof = 1;
    endtask

    initial begin
        if (!$value$plusargs("vec=%s", s)) $fatal(1, "need +vec");
        fv = $fopen(s, "r");
        if ($value$plusargs("out=%s", s)) fo = $fopen(s, "w");
        void'($value$plusargs("max=%b", max));
        void'($value$plusargs("budget=%h", budget));
        void'($value$plusargs("sample=%d", sample));
        void'($value$plusargs("force=%d", force_exact));
        void'($value$plusargs("gaps=%d", gaps));
        void'($value$plusargs("from=%d", from));
        for (k = 0; k < LANES; k++) exp_acc[k] = 0;
        repeat (4) @(posedge clk);
        #0.5 rst_n = 1;
        next_vec;
        while (!eof) begin
            @(posedge clk); #0.5;
            // the values held during the edge decide whether the operation was taken
            if (($urandom & 255) < gaps) in_valid = 0;
            else begin
                in_valid = 1; in_last = nl; in_crit = nc; in_a = na; in_b = nb;
                #(`PERIOD/2.0);                      // in_ready depends on state only
                if (in_ready) begin
                    ops++;
                    if (rec) ops_rec++;
                    all0 = all0 && nc == 0;
                    for (k = 0; k < LANES; k++)
                        exp_acc[k] = exp_acc[k] + $signed(na[16*k +: 16]) * $signed(nb[16*k +: 16]);
                    if (nl) begin
                        for (k = 0; k < LANES; k++) begin
                            q_acc[wp][40*k +: 40] = exp_acc[k]; exp_acc[k] = 0;
                        end
                        q_crit[wp] = nc; q_crit0[wp] = all0; wp++; all0 = 1;
                    end
                    if (ops == from) begin
                        rec = 1;
                        void'($value$plusargs("sample2=%d", sample));
                        if ($value$plusargs("vcd=%s", s)) begin $dumpfile(s); $dumpvars(0, dut); end
                    end
                    next_vec;
                end else stalls++;
            end
        end
        @(posedge clk); #0.5 in_valid = 0; rec = 0;
        repeat (8) @(posedge clk);
        if (rp != wp) begin errors++; $display("missing results"); end
        $display("RESULT ops=%0d stalls=%0d results=%0d errors=%0d level=%b rec_ops=%0d rec_cycles=%0d",
                 ops, stalls, results, errors, stat_level, ops_rec, op_cycles);
        $finish;
    end

    always @(posedge clk) if (rec) op_cycles++;

    always @(negedge clk) if (rst_n && out_valid) begin
        results++;
        if (fo != 0) $fwrite(fo, "%0d %0d %0d", q_crit[rp], out_exact, stat_level);
        for (k = LANES-1; k >= 0; k--) begin
            got = out_acc[40*k +: 40]; want = q_acc[rp][40*k +: 40];
            if (fo != 0) $fwrite(fo, " %0d", got - want);
            if ((out_exact !== 1'b0 || q_crit0[rp]) && got !== want) errors++;
            if (^got === 1'bx) errors++;
        end
        if (q_crit0[rp] && !out_exact) errors++;
        if (fo != 0) $fwrite(fo, "\n");
        rp++;
    end
endmodule
