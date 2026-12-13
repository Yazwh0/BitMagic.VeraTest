# Radiant build of vera_module.rdf, then two timing reports for summary.py: full.twr with the design's own constraints,
# and bus.twr with bus-timing.ldc in their place, which times the capture of the CPU bus as the build was placed
prj_open vera_module.rdf
prj_run Synthesis -impl impl
prj_run Map -impl impl
prj_run PAR -impl impl
prj_run Export -impl impl
prj_close
cd impl
set radiant [file dirname [file dirname [file dirname [info nameofexecutable]]]]
set timing [file join $radiant ispfpga bin nt64 timing.exe]
catch {exec $timing -sethld -v 400 -u 400 -endpoints 3000 -nperend 1 -sp High-Performance_1.2V -hsp m -rpt full.twr vera_module_impl.udb} msg
puts $msg
catch {exec $timing -db-file vera_module_impl.udb -logical-db-file vera_module_impl_syn.udb -logical-sdc-file ../bus-timing.ldc -sethld -v 400 -u 400 -endpoints 5000 -nperend 1 -sp High-Performance_1.2V -hsp m -rpt-file bus.twr} msg
puts $msg
