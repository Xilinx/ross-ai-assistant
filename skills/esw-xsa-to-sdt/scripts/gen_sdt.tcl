#Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
#SPDX-License-Identifier: MIT
# =============================================================================
# gen_sdt.tcl — SDTGen Agent Template
# =============================================================================
# Standalone template that drives sdtgen via its set_dt_param/generate_sdt API.
# Board/overlay DTS inputs are supplied through -user_dts with .dtsi filenames
# (preferred over the deprecated -board_dts; -include_dts remains an alias).
# Omit -user_dts to skip Linux board DTSI input. SDTGen may still copy a
# Zephyr board DTSI automatically from the XSA board metadata.
#
# Arguments:
#   -xsa_path     <path>       Path to XSA file (required)
#   -outdir       <path>       Output directory for SDT (default: ./sdt_output)
#   -user_dts     <dtsi ...>   (Optional) One or more board/overlay .dtsi files,
#                              e.g. -user_dts zcu102-rev1.0.dtsi ./overlay.dtsi
#   -zocl         <0|1>        (Optional) Enable the Zocl device-tree node
#   -- <native args>          Additional set_dt_param arguments
#   -debug        <0|1>        Enable debug/trace output
#
# Usage:
#   # eval board
#   sdtgen gen_sdt.tcl -xsa_path ./design.xsa -outdir ./sdt_output \
#          -user_dts zcu102-rev1.0.dtsi -debug 1
#   # board + custom overlay
#   sdtgen gen_sdt.tcl -xsa_path ./design.xsa -outdir ./sdt_output \
#          -user_dts zcu102-rev1.0.dtsi ./my_overlay.dtsi -zocl 0 -debug 1
# =============================================================================

# Returns the domain YAML and the native value for set_dt_param.
proc esw_zocl_params {params {absolute_path 0}} {
    if {$params in {enable disable}} {
        return [list "" $params]
    }
    if {$params eq "" || [catch {dict size $params}]} {
        error "Native -zocl requires enable, disable, or a Tcl dictionary of key-value pairs"
    }
    if {![dict exists $params domain-yaml]} {
        return [list "" $params]
    }
    set yaml [dict get $params domain-yaml]
    if {$yaml eq "" || [regexp {\s} $yaml]} {
        error "ZOCL domain YAML must be nonempty and contain no whitespace"
    }
    if {$absolute_path && [file pathtype $yaml] eq "relative"} {
        set yaml [file join [pwd] $yaml]
    }
    dict set params domain-yaml $yaml
    if {![dict exists $params vpp_hier_name]} {
        dict set params vpp_hier_name VitisRegion
    }
    return [list $yaml $params]
}

proc esw_generate_sdt {params} {
    set_dt_param {*}$params
    generate_sdt
}

if {[info exists ::env(ESW_SDTGEN_INSPECT_ZOCL)]} {
    if {[catch {esw_zocl_params $::env(ESW_SDTGEN_INSPECT_ZOCL) 1} result]} {
        puts stderr "ERROR: $result"
        exit 1
    }
    lassign $result yaml params
    if {$yaml ne ""} {
        puts $yaml
        puts $params
    }
    return
}

if {[info exists ::env(ESW_SDTGEN_ARGS_FILE)]} {
    set stream [open $::env(ESW_SDTGEN_ARGS_FILE) r]
    fconfigure $stream -translation binary
    set params [lrange [split [encoding convertfrom utf-8 [read $stream]] \x00] 0 end-1]
    close $stream
    esw_generate_sdt $params
    return
}

# --- Parse arguments ---
set xsa_path ""
set outdir "./sdt_output"
set user_dts [list]
set zocl_enable 0
set zocl_domain_yaml ""
set debug_mode 0
set native_args {}

for { set i 0 } { $i < $argc } { incr i } {
    switch -- [lindex $argv $i] {
        "-xsa_path" {
            incr i
            set xsa_path [lindex $argv $i]
        }
        "-outdir" {
            incr i
            set outdir [lindex $argv $i]
        }
        "-user_dts" {
            # Collect all following tokens until the next -flag (supports
            # multiple .dtsi files: -user_dts board.dtsi overlay.dtsi)
            while { $i + 1 < $argc && ![string match "-*" [lindex $argv [expr {$i + 1}]]] } {
                incr i
                lappend user_dts [lindex $argv $i]
            }
        }
        "-zocl" {
            incr i
            set zocl_enable [lindex $argv $i]
        }
        "-debug" {
            incr i
            set debug_mode [lindex $argv $i]
        }
        "--" {
            set native_args [lrange $argv [expr {$i + 1}] end]
            break
        }
        default {
            puts stderr "ERROR: Unknown option: [lindex $argv $i]"
            exit 1
        }
    }
}

# --- Validate inputs ---
set native_zocl 0
for {set i 0} {$i < [llength $native_args]} {incr i} {
    set arg [lindex $native_args $i]
    switch -- $arg {
        -xsa - -dir - -help - -list_boards {
            puts stderr "ERROR: $arg is managed by the template or requires a direct SDTGen invocation"
            exit 1
        }
        -zocl {
            if { $zocl_enable || $native_zocl } {
                puts stderr "ERROR: Specify ZOCL once, using native -zocl or the legacy template flag"
                exit 1
            }
            set native_zocl 1
            incr i
            if {[catch {esw_zocl_params [lindex $native_args $i]} result]} {
                puts stderr "ERROR: $result"
                exit 1
            }
            lassign $result zocl_domain_yaml params
            lset native_args $i $params
        }
    }
}
if { $zocl_domain_yaml ne "" && ![file isfile $zocl_domain_yaml] } {
    puts stderr "ERROR: ZOCL domain YAML not found: $zocl_domain_yaml"
    exit 1
}
if { $xsa_path eq "" } {
    puts "ERROR: -xsa_path is required"
    exit 1
}
if { ![file exists $xsa_path] } {
    puts "ERROR: XSA file not found: $xsa_path"
    exit 1
}
# Only path-like -user_dts entries (containing a slash) are validated on disk;
# bare board names like zcu102-rev1.0.dtsi are resolved by sdtgen from its repo.
foreach d $user_dts {
    if { [string match "*/*" $d] && ![file exists $d] } {
        puts "ERROR: user_dts file not found: $d"
        exit 1
    }
}

# --- Clean output directory ---
if { [file exists $outdir] } {
    puts "INFO: Cleaning existing output directory: $outdir"
    file delete -force $outdir
}

# --- Configure SDTGen ---
puts "INFO: Configuring SDTGen..."
puts "  XSA:        $xsa_path"
puts "  Output:     $outdir"
if { [llength $user_dts] > 0 } { puts "  user_dts:    $user_dts" }

set params [list -xsa $xsa_path -dir $outdir]

if { $zocl_enable } {
    lappend params -zocl enable
    puts "  Zocl: enabled"
}

if { [llength $user_dts] > 0 } {
    lappend params -user_dts {*}$user_dts
}

if { $debug_mode } {
    lappend params -debug enable -trace enable
    puts "  Debug: enabled"
    puts "  Trace: enabled"
}

# --- Generate SDT ---
puts ""
puts "INFO: Generating System Device Tree..."
set start_time [clock seconds]

esw_generate_sdt [concat $params $native_args]

set end_time [clock seconds]
set duration [expr {$end_time - $start_time}]
puts ""
puts "INFO: SDT generation completed in ${duration}s"
puts "INFO: Output at: $outdir"

# --- List output files ---
puts ""
puts "Generated files:"
foreach f [glob -nocomplain "${outdir}/*"] {
    set size [file size $f]
    puts "  [file tail $f] (${size} bytes)"
}
