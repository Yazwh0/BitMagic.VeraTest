// Lattice Radiant primitives VERA uses, as black boxes, so Yosys can count the logic around them
(* blackbox *)
module WARMBOOT(input S1, input S0, input BOOT);
endmodule

(* blackbox *)
module SP256K(input CK, input [13:0] AD, input [15:0] DI, output [15:0] DO, input [3:0] MASKWE, input WE, input CS,
              input STDBY, input SLEEP, input PWROFF_N);
endmodule
