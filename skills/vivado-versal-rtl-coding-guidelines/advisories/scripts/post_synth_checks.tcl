# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
# post_synth_checks.tcl -- netlist-level candidates for the Versal RTL design
# advisories (C2, A2/G1, S5, T1, T2, T3, T5, T6, B1), applicability counts, and
# RAM inference messages from the synthesis log (evidence for M3/M5/M7/M9).
# Read-only: it never changes the design, constraints or run settings.
#
# In an open synthesized design (Vivado MCP session or Tcl console):
#     set ::VRDA_OUT       <dir>/candidates_synth.json   ;# default ./candidates_synth.json
#     set ::VRDA_RTL_JSON  <dir>/candidates_rtl.json     ;# optional, enables C2
#     set ::VRDA_MIGRATION 1                             ;# optional, emits G1 (default: RTL scan flag)
#     set ::VRDA_SYNTH_LOG <synth log>                   ;# optional; default synth_1/runme.log
#     source <skill>/scripts/post_synth_checks.tcl
#
# Batch, from a checkpoint:
#     vivado -mode batch -source post_synth_checks.tcl \
#            -tclargs <synth.dcp> <out.json> [<candidates_rtl.json>] [migration]

namespace eval vrda {
    variable candidates {}
    variable checks [dict create]
    variable log_evidence {}
    variable seq 0
    variable RESET_FANOUT 10000
    variable CONTROL_SETS 10000
    variable DT_FANOUT 100
    variable MAX_PATHS 200
    variable MAX_PER_CHECK 10
    variable HARD_REF {^(PS9|PS11|PSXL|PMC_.*|CPM.*|NOC_NMU.*|NOC_NSU.*|NOC_NPS.*|NOC2_.*|DDRMC.*|AIE_.*|AIE2.*|AIE_PL_.*|GTY.*|GTYP.*|GTM.*|HSC.*|DCMAC.*|MRMAC.*|ILKN.*|PCIE.*)$}
    variable HARD_HIER {(?i)(versal_cips|_cips_|axi_noc|noc_|smartconnect|ai_engine|aie_)}
    variable INSERTED_BUF {(_BUFG(_inst)?|_BUFGCE(_inst)?|_bufg_place|_BUFG_GT_inst)$}
}

proc vrda::json_str {s} {
    if {$s eq "null"} { return null }
    set map [list "\\" "\\\\" "\"" "\\\"" "\n" "\\n" "\r" "\\r" "\t" "\\t"]
    set out [string map $map $s]
    regsub -all {[\x00-\x1f]} $out {} out
    return "\"$out\""
}

proc vrda::set_check {rule evaluated note} {
    variable checks
    dict set checks $rule [list $evaluated $note]
}

proc vrda::add {adv rule location snippet message} {
    variable candidates
    variable seq
    incr seq
    lappend candidates [list [format "SYN-%04d" $seq] $adv $rule $location $snippet $message]
}

proc vrda::count {filter} {
    return [llength [get_cells -hier -quiet -filter $filter]]
}

proc vrda::path_cells_ref {path} {
    return [get_property REF_NAME [get_cells -quiet -of_objects $path]]
}

proc vrda::path_text {path} {
    set slack [get_property SLACK $path]
    set lv [get_property LOGIC_LEVELS $path]
    set sp [get_property STARTPOINT_PIN $path]
    set ep [get_property ENDPOINT_PIN $path]
    return [list $slack $lv $sp $ep]
}

proc vrda::endpoint_group {path} {
    set ep [get_property ENDPOINT_PIN $path]
    regsub {/[^/]+$} $ep {} cell
    regsub -all {\[[0-9]+\]} $cell {[*]} cell
    return $cell
}

proc vrda::failing_paths {} {
    variable MAX_PATHS
    if {[llength [all_clocks]] == 0} { return {} }
    return [get_timing_paths -quiet -setup -max_paths $MAX_PATHS -nworst 1 -slack_lesser_than 0]
}

# ----------------------------------------------------------------- metrics
proc vrda::metrics {} {
    set m [dict create]
    dict set m part [get_property PART [current_design]]
    dict set m top [get_property TOP [current_design]]
    dict set m dsp_cells [vrda::count {REF_NAME =~ DSP58* || REF_NAME == DSP48E5 || REF_NAME == DSPFP32 || REF_NAME == DSPCPLX}]
    dict set m dspcplx_cells [vrda::count {REF_NAME == DSPCPLX}]
    dict set m bram_cells [vrda::count {REF_NAME =~ RAMB36E5* || REF_NAME =~ RAMB18E5*}]
    dict set m uram_cells [vrda::count {REF_NAME =~ URAM288*}]
    dict set m lutram_cells [vrda::count {PRIMITIVE_GROUP == CLB && PRIMITIVE_SUBGROUP == LUTRAM}]
    dict set m lookahead8_cells [vrda::count {REF_NAME == LOOKAHEAD8}]
    dict set m registers [vrda::count {PRIMITIVE_GROUP == REGISTER}]
    dict set m clocks [llength [all_clocks]]
    set wns null
    if {[llength [all_clocks]] > 0} {
        set worst [get_timing_paths -quiet -setup -max_paths 1 -nworst 1]
        if {[llength $worst] > 0 && [get_property SLACK $worst] ne ""} { set wns [get_property SLACK $worst] }
    }
    dict set m wns $wns
    return $m
}

# ------------------------------------------------------------------ checks
proc vrda::c2_dspcplx_missing {rtl_json} {
    set cells [vrda::count {REF_NAME == DSPCPLX}]
    if {$rtl_json eq "" || ![file exists $rtl_json]} {
        vrda::set_check c2_dspcplx_missing false "RTL DSPCPLX count unknown: pass candidates_rtl.json (::VRDA_RTL_JSON)"
        return
    }
    set fh [open $rtl_json r]; set txt [read $fh]; close $fh
    set rtl 0
    regexp {"DSPCPLX"\s*:\s*([0-9]+)} $txt -> rtl
    if {$cells < $rtl} {
        vrda::add VRDA-C2 c2_dspcplx_missing "DSPCPLX cells" \
            "RTL instantiates $rtl DSPCPLX; synthesized netlist has $cells" \
            "[expr {$rtl - $cells}] DSPCPLX instance(s) were removed or remapped by synthesis"
    }
    vrda::set_check c2_dspcplx_missing true "$rtl DSPCPLX in RTL, $cells in the netlist"
}

proc vrda::a2_lookahead_critical {paths migration} {
    variable MAX_PER_CHECK
    if {[llength [all_clocks]] == 0} {
        vrda::set_check a2_lookahead_critical false "no clocks are constrained, so critical paths are unknown"
        return
    }
    set worst [dict create]
    set count [dict create]
    foreach p $paths {
        set refs [vrda::path_cells_ref $p]
        set n [llength [lsearch -all -exact $refs LOOKAHEAD8]]
        if {$n == 0} continue
        set g [vrda::endpoint_group $p]
        dict incr count $g
        if {![dict exists $worst $g]} { dict set worst $g [list $p $n] }
    }
    set hits 0
    dict for {g val} $worst {
        lassign $val p n
        set cnt [dict get $count $g]
        lassign [vrda::path_text $p] slack lv sp ep
        set snip "slack $slack ns, $lv logic levels, $n LOOKAHEAD8: $sp -> $ep ($cnt failing endpoint(s) on $g)"
        vrda::add VRDA-A2 a2_lookahead_critical "endpoints $g" $snip "failing setup paths through LOOKAHEAD8 cells"
        if {$migration} {
            vrda::add VRDA-G1 a2_lookahead_critical "endpoints $g" $snip "migrated design: failing setup paths through LOOKAHEAD8 cells"
        }
        if {[incr hits] >= $MAX_PER_CHECK} break
    }
    vrda::set_check a2_lookahead_critical true "[llength $paths] failing setup path(s) inspected; $hits endpoint group(s) contain LOOKAHEAD8"
}

proc vrda::s5_control_sets {} {
    variable CONTROL_SETS
    set rpt [report_control_sets -quiet -return_string]
    set total -1
    regexp {Total control sets\s*\|\s*([0-9]+)} $rpt -> total
    if {$total < 0} {
        vrda::set_check s5_control_sets false "could not parse report_control_sets"
        return
    }
    if {$total > $CONTROL_SETS} {
        vrda::add VRDA-S5 s5_control_sets "design" "$total unique control sets (threshold $CONTROL_SETS)" \
            "control-set count above $CONTROL_SETS"
    }
    vrda::set_check s5_control_sets true "$total control sets"
}

proc vrda::is_hard {pin} {
    variable HARD_REF
    variable HARD_HIER
    set cell [get_cells -quiet -of_objects [get_pins -quiet $pin]]
    if {[llength $cell] == 0} { return 0 }
    set ref [get_property REF_NAME $cell]
    if {[regexp $HARD_REF $ref]} { return 1 }
    if {[regexp $HARD_HIER [get_property NAME $cell]]} { return 1 }
    return 0
}

proc vrda::t1_hardblock_paths {paths} {
    variable MAX_PER_CHECK
    variable HARD_REF
    if {[llength [all_clocks]] == 0} {
        vrda::set_check t1_hardblock_paths false "no clocks are constrained"
        return
    }
    set hard [llength [get_cells -hier -quiet -filter {IS_PRIMITIVE && (REF_NAME =~ PS9* || REF_NAME =~ NOC* || REF_NAME =~ AIE* || REF_NAME =~ CPM* || REF_NAME =~ DDRMC*)}]]
    set seen [dict create]
    set hits 0
    foreach p $paths {
        lassign [vrda::path_text $p] slack lv sp ep
        set which ""
        if {[vrda::is_hard $sp]} { set which "starts" } elseif {[vrda::is_hard $ep]} { set which "ends" }
        if {$which eq ""} continue
        set g [vrda::endpoint_group $p]
        if {[dict exists $seen $g]} continue
        dict set seen $g 1
        vrda::add VRDA-T1 t1_hardblock_paths "endpoints $g" "slack $slack ns, $lv logic levels: $sp -> $ep" \
            "failing path $which at a hard-block interface"
        if {[incr hits] >= $MAX_PER_CHECK} break
    }
    vrda::set_check t1_hardblock_paths true "$hard hard-block cell(s); $hits failing path(s) at their interfaces"
}

proc vrda::t2_debug_dont_touch {} {
    variable DT_FANOUT
    variable MAX_PER_CHECK
    set cores [get_cells -hier -quiet -filter {!IS_PRIMITIVE && (REF_NAME =~ "*ila*" || REF_NAME =~ "*vio*" || ORIG_REF_NAME =~ "*ila*" || ORIG_REF_NAME =~ "*vio*")}]
    set cores [lsort -unique [concat $cores [get_debug_cores -quiet]]]
    set ncore 0
    foreach c $cores {
        if {[string match "*dbg_hub*" $c]} continue
        incr ncore
        set ref [get_property -quiet REF_NAME [get_cells -quiet $c]]
        vrda::add VRDA-T2 t2_debug_dont_touch "cell $c" "debug core $c ($ref)" "ILA/VIO core present in the design"
        if {$ncore >= $MAX_PER_CHECK} break
    }
    set lim [expr {$DT_FANOUT + 1}]
    set nets [get_nets -hier -quiet -top_net_of_hierarchical_group -filter "DONT_TOUCH == TRUE && FLAT_PIN_COUNT > $lim"]
    set nnet 0
    foreach n $nets {
        set fo [expr {[get_property FLAT_PIN_COUNT $n] - 1}]
        vrda::add VRDA-T2 t2_debug_dont_touch "net $n" "DONT_TOUCH net $n with fanout $fo" "DONT_TOUCH on a net with fanout above $DT_FANOUT"
        if {[incr nnet] >= $MAX_PER_CHECK} break
    }
    vrda::set_check t2_debug_dont_touch true "$ncore debug core(s); [llength $nets] DONT_TOUCH net(s) with fanout above $DT_FANOUT"
}

proc vrda::t3_io_bufgce {} {
    variable INSERTED_BUF
    if {[llength [all_clocks]] == 0} {
        vrda::set_check t3_io_bufgce false "no clocks are constrained"
        return
    }
    set io_clocks {}
    set ins [all_inputs]
    set outs [all_outputs]
    if {[llength $ins]} {
        foreach p [get_timing_paths -quiet -from $ins -max_paths 100 -nworst 1] {
            set c [get_property STARTPOINT_CLOCK $p]
            if {$c ne ""} { lappend io_clocks $c }
        }
    }
    if {[llength $outs]} {
        foreach p [get_timing_paths -quiet -to $outs -max_paths 100 -nworst 1] {
            set c [get_property ENDPOINT_CLOCK $p]
            if {$c ne ""} { lappend io_clocks $c }
        }
    }
    set io_clocks [lsort -unique $io_clocks]
    set hits 0
    foreach clk $io_clocks {
        set src [get_property -quiet SOURCE_PINS [get_clocks -quiet $clk]]
        set port [get_ports -quiet $src]
        if {[llength $port] == 0} continue
        foreach b [all_fanout -quiet -from $port -flat -only_cells -levels 3] {
            set ref [get_property REF_NAME $b]
            if {![string match "BUFG*" $ref]} continue
            if {![regexp $INSERTED_BUF [get_property NAME $b]]} continue
            vrda::add VRDA-T3 t3_io_bufgce "clock $clk" \
                "set_input_delay/set_output_delay on clock $clk; tool-inserted $ref $b on its path from port $port" \
                "IO delays are referenced to a clock that passes through a tool-inserted $ref"
            incr hits
            break
        }
    }
    vrda::set_check t3_io_bufgce true "[llength $io_clocks] clock(s) referenced by IO delays; $hits through tool-inserted buffers"
}

proc vrda::t5_reset_fanout {} {
    variable RESET_FANOUT
    set lim [expr {$RESET_FANOUT + 1}]
    set nets [get_nets -hier -quiet -top_net_of_hierarchical_group -filter "FLAT_PIN_COUNT > $lim && TYPE != GLOBAL_CLOCK && TYPE != POWER && TYPE != GROUND"]
    set hits 0
    foreach n $nets {
        set rp [llength [get_pins -quiet -leaf -of_objects $n -filter {DIRECTION == IN && (REF_PIN_NAME == R || REF_PIN_NAME == S || REF_PIN_NAME == CLR || REF_PIN_NAME == PRE)}]]
        if {$rp <= $RESET_FANOUT} continue
        set direct [get_property -quiet DIRECT_RESET $n]
        set drv [get_cells -quiet -of_objects [get_pins -quiet -leaf -of_objects $n -filter {DIRECTION == OUT}]]
        if {$direct eq "" && [llength $drv]} { set direct [get_property -quiet DIRECT_RESET $drv] }
        if {[string is true -strict $direct] || [string equal -nocase $direct yes]} continue
        vrda::add VRDA-T5 t5_reset_fanout "net $n" "reset net $n drives $rp reset pins; no DIRECT_RESET" \
            "reset fanout above $RESET_FANOUT without DIRECT_RESET"
        incr hits
    }
    vrda::set_check t5_reset_fanout true "[llength $nets] net(s) above $RESET_FANOUT loads inspected; $hits reset net(s) flagged"
}

proc vrda::t6_loc_bufg {} {
    variable INSERTED_BUF
    set regs [get_cells -hier -quiet -filter {IS_LOC_FIXED == 1 && PRIMITIVE_GROUP == REGISTER}]
    set seen [dict create]
    foreach r [lrange $regs 0 4999] {
        set cpin [get_pins -quiet $r/C]
        if {[llength $cpin] == 0} continue
        set net [get_nets -quiet -of_objects $cpin]
        set drv [get_cells -quiet -of_objects [get_pins -quiet -leaf -of_objects $net -filter {DIRECTION == OUT}]]
        if {[llength $drv] == 0} continue
        if {![string match "BUFG*" [get_property REF_NAME $drv]]} continue
        if {![regexp $INSERTED_BUF [get_property NAME $drv]]} continue
        dict lappend seen $drv $r
    }
    dict for {buf rs} $seen {
        vrda::add VRDA-T6 t6_loc_bufg "cell $buf" \
            "[llength $rs] LOC-fixed register(s) (e.g. [lindex $rs 0]) clocked by tool-inserted [get_property REF_NAME $buf] $buf" \
            "fixed-location registers on a synthesis-inserted global buffer"
    }
    vrda::set_check t6_loc_bufg true "[llength $regs] LOC-fixed register(s); [dict size $seen] tool-inserted buffer(s) drive them"
}

proc vrda::b1_bram_cascade_init {} {
    variable MAX_PER_CHECK
    set groups [dict create]
    foreach c [get_cells -hier -quiet -filter {REF_NAME =~ RAMB36E5* || REF_NAME =~ RAMB18E5*}] {
        set ca [get_property -quiet CASCADE_ORDER_A $c]
        set cb [get_property -quiet CASCADE_ORDER_B $c]
        if {($ca eq "" || $ca eq "NONE") && ($cb eq "" || $cb eq "NONE")} continue
        set init 0
        set ifile [get_property -quiet INIT_FILE $c]
        if {$ifile ne "" && $ifile ne "NONE"} { set init 1 }
        for {set k 0} {!$init && $k < 128} {incr k} {
            set v [get_property -quiet [format "INIT_%02X" $k] $c]
            if {$v eq ""} break
            if {[regexp {'h0*[1-9A-Fa-f]} $v]} { set init 1 }
        }
        if {!$init} continue
        regsub {(_bram)?_[0-9]+$} [get_property NAME $c] {} base
        dict lappend groups $base $c
    }
    set n 0
    dict for {base cells} $groups {
        set orders [lsort -unique [get_property -quiet CASCADE_ORDER_A [get_cells $cells]]]
        vrda::add VRDA-B1 b1_bram_cascade_init "memory $base" \
            "[llength $cells] cascaded [get_property REF_NAME [lindex $cells 0]] cell(s) ($base*) with initial contents; CASCADE_ORDER_A [join $orders /]" \
            "cascaded block RAM holding initial contents"
        if {[incr n] >= $MAX_PER_CHECK} break
    }
    vrda::set_check b1_bram_cascade_init true "[dict size $groups] cascaded block RAM group(s) with initial contents"
}

proc vrda::synth_log {} {
    if {[info exists ::VRDA_SYNTH_LOG] && [file exists $::VRDA_SYNTH_LOG]} { return $::VRDA_SYNTH_LOG }
    if {![catch {get_runs -quiet synth_1} run] && $run ne ""} {
        set f [file join [get_property DIRECTORY $run] runme.log]
        if {[file exists $f]} { return $f }
    }
    return ""
}

# RAM inference messages are evidence for the RTL checks M3/M5/M7/M9; the
# message alone cannot tell which coding problem caused it, so it is reported
# as log_evidence for the agent instead of a candidate.
proc vrda::uram_log_evidence {} {
    variable log_evidence
    set log [vrda::synth_log]
    if {$log eq ""} {
        vrda::set_check uram_log_evidence false "synthesis log not found (set ::VRDA_SYNTH_LOG)"
        return
    }
    set fh [open $log r]
    set n 0
    set seen [dict create]
    while {[gets $fh line] >= 0} {
        if {![regexp {\[(Synth 8-[0-9]+)\]} $line -> mid]} continue
        if {![regexp -nocase {ram_style|ultra|URAM} $line]} continue
        set line [string trim $line]
        if {[dict exists $seen $line]} continue
        dict set seen $line 1
        set mem ""
        if {![regexp {RAM "([^"]+)"} $line -> mem]} {
            regexp {(?:signal|RAM)\s+'?([A-Za-z_][\w/\[\]:.]*)} $line -> mem
        }
        lappend log_evidence [list $mid $mem $line]
        if {[incr n] >= 50} break
    }
    close $fh
    vrda::set_check uram_log_evidence true "$n UltraRAM inference message(s) in [file tail $log]"
}

# ------------------------------------------------------------------ output
proc vrda::write_json {path metrics migration} {
    variable candidates
    variable checks
    variable log_evidence
    set m $metrics
    set app [list \
        dsp [expr {[dict get $m dsp_cells] > 0}] \
        dspcplx [expr {[dict get $m dspcplx_cells] > 0}] \
        memory [expr {[dict get $m bram_cells] + [dict get $m uram_cells] + [dict get $m lutram_cells] > 0}] \
        uram [expr {[dict get $m uram_cells] > 0}] \
        migration [expr {$migration ? 1 : 0}]]
    set fh [open $path w]
    puts $fh "\{"
    puts $fh "  \"tool\": \"post_synth_checks.tcl\","
    puts $fh "  \"schema_version\": 1,"
    puts $fh "  \"generated\": [vrda::json_str [clock format [clock seconds] -format %Y-%m-%dT%H:%M:%SZ -gmt 1]],"
    puts $fh "  \"vivado_version\": [vrda::json_str [version -short]],"
    set mi {}
    dict for {k v} $m {
        if {[string is double -strict $v]} { lappend mi "    \"$k\": $v" } else { lappend mi "    \"$k\": [vrda::json_str $v]" }
    }
    puts $fh "  \"metrics\": \{\n[join $mi ",\n"]\n  \},"
    set ai {}
    foreach {k v} $app { lappend ai "    \"$k\": [expr {$v ? "true" : "false"}]" }
    puts $fh "  \"applicability\": \{\n[join $ai ",\n"]\n  \},"
    set ci {}
    dict for {rule val} $checks {
        lassign $val ev note
        lappend ci "    \"$rule\": \{\"evaluated\": [expr {$ev ? "true" : "false"}], \"note\": [vrda::json_str $note]\}"
    }
    puts $fh "  \"checks\": \{\n[join $ci ",\n"]\n  \},"
    set li {}
    foreach e $log_evidence {
        lassign $e mid mem text
        lappend li "    \{\"message_id\": [vrda::json_str $mid], \"memory\": [vrda::json_str $mem], \"text\": [vrda::json_str $text]\}"
    }
    puts $fh "  \"log_evidence\": \[\n[join $li ",\n"]\n  \],"
    set ki {}
    foreach c $candidates {
        lassign $c key adv rule loc snip msg
        lappend ki "    \{\"key\": \"$key\", \"id\": \"$adv\", \"rule\": \"$rule\", \"file\": null, \"line\": null, \"location\": [vrda::json_str $loc], \"snippet\": [vrda::json_str $snip], \"message\": [vrda::json_str $msg]\}"
    }
    puts $fh "  \"candidates\": \[\n[join $ki ",\n"]\n  \]"
    puts $fh "\}"
    close $fh
}

proc vrda::run {out rtl_json migration} {
    variable candidates
    variable checks
    variable seq
    variable log_evidence
    set candidates {}
    set checks [dict create]
    set seq 0
    set log_evidence {}
    if {[catch {current_design} err]} {
        error "post_synth_checks.tcl: no open design ($err). Open the synthesized design or pass a checkpoint."
    }
    set metrics [vrda::metrics]
    set paths [vrda::failing_paths]
    foreach step [list \
            [list vrda::c2_dspcplx_missing $rtl_json] \
            [list vrda::a2_lookahead_critical $paths $migration] \
            [list vrda::s5_control_sets] \
            [list vrda::t1_hardblock_paths $paths] \
            [list vrda::t2_debug_dont_touch] \
            [list vrda::t3_io_bufgce] \
            [list vrda::t5_reset_fanout] \
            [list vrda::t6_loc_bufg] \
            [list vrda::b1_bram_cascade_init] \
            [list vrda::uram_log_evidence]] {
        set rule [string map {vrda:: ""} [lindex $step 0]]
        if {[catch {{*}$step} err]} {
            vrda::set_check $rule false "check failed: $err"
        }
    }
    vrda::write_json $out $metrics $migration
    puts "VRDA: [llength $candidates] synthesis candidate(s) written to $out"
    return $out
}

# ------------------------------------------------------------------ entry
set vrda_out [expr {[info exists ::VRDA_OUT] ? $::VRDA_OUT : [file join [pwd] candidates_synth.json]}]
set vrda_rtl [expr {[info exists ::VRDA_RTL_JSON] ? $::VRDA_RTL_JSON : ""}]
set vrda_mig [expr {[info exists ::VRDA_MIGRATION] ? $::VRDA_MIGRATION : ""}]
if {[info exists ::argv] && [llength $::argv] >= 1 && [string match "*.dcp" [lindex $::argv 0]]} {
    open_checkpoint [lindex $::argv 0]
    if {[llength $::argv] >= 2} { set vrda_out [lindex $::argv 1] }
    if {[llength $::argv] >= 3} { set vrda_rtl [lindex $::argv 2] }
    if {[llength $::argv] >= 4} { set vrda_mig [string is true -strict [lindex $::argv 3]] }
}
# Unset: follow the RTL scan, which flags migration when UltraScale+ primitives are instantiated.
if {$vrda_mig eq ""} {
    set vrda_mig 0
    if {$vrda_rtl ne "" && [file readable $vrda_rtl]} {
        set fh [open $vrda_rtl r]
        set txt [read $fh]
        close $fh
        set vrda_mig [regexp {"flags"\s*:\s*\{[^\}]*"migration"\s*:\s*true} $txt]
    }
}
file mkdir [file dirname [file normalize $vrda_out]]
vrda::run $vrda_out $vrda_rtl $vrda_mig
