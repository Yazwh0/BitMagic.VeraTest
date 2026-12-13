# Radiant build of vera_module.rdf, then a full timing report (full.twr) for summary.py
prj_open vera_module.rdf
prj_run Synthesis -impl impl
prj_run Map -impl impl
prj_run PAR -impl impl
prj_run Export -impl impl
prj_close
cd impl
set radiant [file dirname [file dirname [file dirname [info nameofexecutable]]]]
catch {exec [file join $radiant ispfpga bin nt64 timing.exe] -sethld -v 400 -u 400 -endpoints 3000 -nperend 1 -sp High-Performance_1.2V -hsp m -rpt full.twr vera_module_impl.udb} msg
puts $msg
