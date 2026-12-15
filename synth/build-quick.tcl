# Radiant synthesis and map only, for the logic used: no place and route, so no timing (synth.ps1 -Quick)
prj_open vera_module.rdf
prj_run Synthesis -impl impl
prj_run Map -impl impl
prj_close
