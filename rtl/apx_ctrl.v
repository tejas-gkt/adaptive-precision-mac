// Closed-loop precision controller.
//
// Every operation carries a criticality class. Class 0 is critical and always exact. For
// classes 1-3 software sets a mean-error budget and the most aggressive level allowed;
// the controller finds the cheapest level that meets the budget on the live data.
//
// It learns from sampled operations. A sampled operation runs twice, once at the level
// being measured and once exactly, and the *exact* result is the one committed. Trying a
// more aggressive level therefore never costs output quality, only one extra cycle.
//
// Samples are collected in blocks of 8 that belong to one class. Per class, blocks
// alternate between:
//     verify: measure the current level.   mean > budget           -> level - 1
//     probe : measure the next level up.   mean <= 3/4 of budget   -> level + 1
// The running sum only grows, so a block ends early once it can no longer pass.
//
// One accumulator and one comparator are shared by all classes. That keeps the controller
// small, at the price of learning about one class at a time.
module apx_ctrl #(
    parameter EW = 16                        // width of errors and budgets
) (
    input  wire            clk,
    input  wire            rst_n,
    input  wire            force_exact,
    input  wire [5:0]      cfg_max_level,    // {class3, class2, class1}
    input  wire [3*EW-1:0] cfg_budget,       // {class3, class2, class1}
    input  wire [2:0]      cfg_sample,       // one sampling slot per 2^(4+cfg_sample) operations
    // issue side
    input  wire            op_fire,
    input  wire [1:0]      op_crit,
    output wire [1:0]      op_level,         // level for the first (or only) pass
    output wire            op_sample,        // run this operation twice
    // measurement side: result of the one sample in flight
    input  wire            err_valid,
    input  wire [EW-1:0]   err_abs,
    output wire [5:0]      level_o
);
    reg  [1:0]    level [1:3];
    reg  [3:1]    phase;                     // 0 verify, 1 probe
    reg           busy;                      // a sample is in flight
    reg  [1:0]    owner;                     // class of the open block, 0 = no open block
    reg           probing;                   // kind of the open block
    reg  [2:0]    cnt;
    reg  [EW+2:0] sum;
    reg  [2:0]    missed;                    // slots in a row not used by the owner

    // ---- issue ----------------------------------------------------------------------
    function [1:0] pick(input [1:0] c, input [5:0] v);
        case (c)
            2'd1:    pick = v[1:0];
            2'd2:    pick = v[3:2];
            2'd3:    pick = v[5:4];
            default: pick = 2'd0;            // class 0 never leaves exact mode
        endcase
    endfunction

    assign level_o = {level[3], level[2], level[1]};
    wire [1:0] maxl    = pick(op_crit, cfg_max_level);
    wire [1:0] raw     = pick(op_crit, level_o);
    wire [1:0] cur     = (raw > maxl) ? maxl : raw;      // software may lower the cap any time
    wire       approx  = !force_exact && maxl != 2'd0;
    wire       ph      = (op_crit == 2'd1 && phase[1]) || (op_crit == 2'd2 && phase[2]) ||
                         (op_crit == 2'd3 && phase[3]);

    reg  [10:0] scnt;
    wire [10:0] smask  = (11'd16 << cfg_sample) - 11'd1;
    wire        slot   = approx && (scnt & smask) == smask;
    wire        open   = owner == 2'd0;
    // At level 0 there is nothing to verify, so probe level 1.
    wire        probe_new = cur < maxl && (ph || cur == 2'd0);
    wire        probe  = open ? probe_new : probing;
    assign op_sample   = slot && !busy && (open || owner == op_crit);
    assign op_level    = !approx ? 2'd0 : (op_sample && probe && cur != 2'd3) ? cur + 2'd1 : cur;

    // ---- learn ----------------------------------------------------------------------
    wire [EW-1:0] budget = (owner == 2'd1) ? cfg_budget[0 +: EW] :
                           (owner == 2'd2) ? cfg_budget[EW +: EW] : cfg_budget[2*EW +: EW];
    wire [EW+2:0] limit  = probing ? {1'b0, budget, 2'b00} + {2'b00, budget, 1'b0}   // 8 * 3/4
                                   : {budget, 3'b000};                               // 8
    wire [EW+3:0] tot    = {1'b0, sum} + {4'd0, err_abs};
    wire          fail   = tot > {1'b0, limit};
    wire          close  = err_valid && (fail || cnt == 3'd7);
    wire          up     = close && probing && !fail;
    wire          down   = close && !probing && fail;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            scnt <= 11'd0; busy <= 1'b0; owner <= 2'd0; probing <= 1'b0;
            cnt <= 3'd0; sum <= 0; missed <= 3'd0;
        end else begin
            if (op_fire && approx) scnt <= scnt + 11'd1;
            if (op_fire && op_sample) begin
                busy <= 1'b1; missed <= 3'd0; owner <= op_crit;
                if (open) begin probing <= probe_new; cnt <= 3'd0; sum <= 0; end
            end else if (op_fire && slot && !busy) begin
                missed <= missed + 3'd1;
                if (missed == 3'd7) owner <= 2'd0;       // owner went quiet: abandon the block
            end
            if (err_valid) begin
                busy <= 1'b0; cnt <= cnt + 3'd1; sum <= tot[EW+2:0];
                if (close) owner <= 2'd0;
            end
        end

    genvar c;
    generate
        for (c = 1; c <= 3; c = c + 1) begin : g_class
            wire [1:0] cap  = cfg_max_level[2*(c-1) +: 2];
            wire       mine = owner == c;
            always @(posedge clk or negedge rst_n)
                if (!rst_n) begin
                    level[c] <= 2'd0; phase[c] <= 1'b0;
                end else begin
                    if (close && mine) phase[c] <= ~probing;
                    if (level[c] > cap)                               level[c] <= cap;
                    else if (mine && down && level[c] != 2'd0)        level[c] <= level[c] - 2'd1;
                    else if (mine && up   && level[c] <  cap)         level[c] <= level[c] + 2'd1;
                end
        end
    endgenerate
endmodule
