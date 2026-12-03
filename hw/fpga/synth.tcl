# Vivado batch flow: out-of-context synthesis, placement and routing of
# fpga_top for one configuration, then utilization and timing reports.
#
# vivado -mode batch -source hw/fpga/synth.tcl -tclargs KANFU PERIOD_NS OUTDIR
#   KANFU      0 = core alone, 1 = core + KAN-RV FU
#   PERIOD_NS  clock constraint on clk_i
#   OUTDIR     report directory
# Part: xc7a100tcsg324-1 (Artix-7 100T).

set kanfu  [lindex $argv 0]
set period [lindex $argv 1]
set outdir [lindex $argv 2]
set part   xc7a100tcsg324-1
file mkdir $outdir

set here [file dirname [file normalize [info script]]]
set hw   [file dirname $here]
set rtl  "$hw/core/rtl"

# core sources from the vendor manifest, RTL only (no bhv/ or sva/ files)
set fh [open "$hw/core/cv32e40x_manifest.flist" r]
set srcs {}
foreach line [split [read $fh] "\n"] {
    set line [string trim $line]
    if {$line eq "" || [string match "//*" $line] || [string match "+*" $line]} continue
    if {[string first {${DESIGN_RTL_DIR}/../} $line] >= 0} continue
    lappend srcs [string map [list {${DESIGN_RTL_DIR}} $rtl] $line]
}
close $fh
lappend srcs "$here/cv32e40x_clock_gate_fpga.sv"
if {$kanfu} {
    lappend srcs "$hw/kanfu/kanfu.sv" "$hw/kanfu/kanfu_xif.sv"
}
lappend srcs "$here/fpga_top.sv"

read_verilog -sv $srcs
set t0 [clock seconds]
synth_design -top fpga_top -part $part -mode out_of_context \
    -include_dirs [list "$rtl/include"] -generic KANFU=$kanfu
create_clock -name clk -period $period [get_ports clk_i]
report_utilization -file "$outdir/util_synth.rpt"
opt_design
place_design
phys_opt_design
route_design
set t1 [clock seconds]
report_utilization -file "$outdir/util_routed.rpt"
report_utilization -hierarchical -hierarchical_depth 3 -file "$outdir/util_routed_hier.rpt"
report_timing_summary -file "$outdir/timing_routed.rpt"
report_timing -max_paths 5 -file "$outdir/timing_paths.rpt"

set wns [get_property SLACK [get_timing_paths -max_paths 1 -setup]]
set fmax [expr {1000.0 / ($period - $wns)}]
set fh [open "$outdir/summary.txt" w]
puts $fh "kanfu=$kanfu part=$part period_ns=$period wns_ns=$wns fmax_mhz=[format %.2f $fmax] flow_wall_s=[expr {$t1 - $t0}]"
close $fh
puts "SUMMARY kanfu=$kanfu period_ns=$period wns_ns=$wns fmax_mhz=[format %.2f $fmax] flow_wall_s=[expr {$t1 - $t0}]"
