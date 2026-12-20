<#
Builds VERA from the vera submodule with Lattice Radiant, on a copy so the submodule isn't touched, and summarises
the result.

    synth\synth.ps1 [-BusTiming] [-Seed <n>] [-Set PROP=value,...] [-Baseline <summary.json>] [-Radiant C:\lscc\radiant\2026.1.1] [-Out <folder>] [-Python <python.exe>]

Every build also has its capture of the CPU bus timed as placed, with bus-timing.ldc (the W65C816S's timing at
VERA's pins), as VERA's own constraints leave it untimed. A write data hold margin under 4 ns is flagged: a 65C816 may
write the wrong data with that build. -Seed <n> places it differently (Radiant's placement start point, 1 by default),
to get a better one. -BusTiming builds with bus-timing.ldc in place of VERA's own constraints, so Radiant places with
the bus timed (the bitstream is otherwise the same design).

-Quick stops after synthesis and map: the logic used, in about a minute, without timing or a bitstream.
-Vera <folder> builds VERA's fpga folder from somewhere else, such as a git worktree, in place of the submodule's.
-Set changes Radiant strategy settings for this build, by name from vera_module1.sty, for example
-Set PROP_LST_FSMEncodeStyle=Binary. -Baseline compares the logic used by each module with an earlier build's summary.json
(each build writes one in <Out>).

Needs Radiant and its licence (LATTICE_LICENSE_FILE, or the one Radiant's installer set up). The bitstream is
<Out>\fpga\impl\vera_module_impl.bin, with "VERA R<major>.<minor>.<build>" from top.v put at the start of its
comment, as the releases have it (stamp.ps1, which does the same for any bitstream).

The device is about 95% full, so place and route doesn't always give the same result: margins move by a nanosecond or
two between runs of the same design, and now and then a connection is left unrouted. A build that fails to route is
tried again, up to -Attempts times.
#>
param(
    [switch]$BusTiming,
    [int]$Seed = 0,
    [string[]]$Set = @(),
    [string]$Baseline,
    [string]$Vera,
    [switch]$Quick,
    [string]$Radiant,
    [string]$Out = (Join-Path $env:TEMP "veratest-synth"),
    [string]$Python,
    [int]$Attempts = 3
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

if (-not $Radiant) {
    $Radiant = Get-ChildItem C:\lscc\radiant -Directory -ErrorAction SilentlyContinue | Sort-Object Name | Select-Object -Last 1 -ExpandProperty FullName
}
$radiantc = Join-Path $Radiant 'bin\nt64\radiantc.exe'
if (-not $Radiant -or -not (Test-Path $radiantc)) { throw "Can't find Radiant: install it, or give -Radiant <its folder>" }

if (Test-Path $Out) { Remove-Item -Recurse -Force $Out }
New-Item -ItemType Directory -Force $Out | Out-Null
if (-not $Vera) { $Vera = Join-Path $root 'vera\fpga' }
Copy-Item -Recurse $Vera (Join-Path $Out 'fpga')
$fpga = Join-Path $Out 'fpga'
Remove-Item -Recurse -Force (Join-Path $fpga 'impl') -ErrorAction SilentlyContinue
Copy-Item (Join-Path $PSScriptRoot $(if ($Quick) { 'build-quick.tcl' } else { 'build.tcl' })) (Join-Path $fpga 'build.tcl')
Copy-Item (Join-Path $PSScriptRoot 'bus-timing.ldc') $fpga
if ($BusTiming) { Copy-Item (Join-Path $PSScriptRoot 'bus-timing.ldc') (Join-Path $fpga 'source\vera_module.ldc') -Force }
# another placement: Radiant's placement start point ("cost table"), 1 in VERA's own settings
if ($Seed -gt 0) {
    $sty = Join-Path $fpga 'vera_module1.sty'
    (Get-Content $sty -Raw) -replace '(name="PROP_PAR_PlcStCostTblParDes" value=")\d+', "`${1}$Seed" | Set-Content $sty -NoNewline
}

# other strategy settings, for trying them out
foreach ($setting in $Set) {
    $name, $value = $setting -split '=', 2
    $sty = Join-Path $fpga 'vera_module1.sty'
    $text = Get-Content $sty -Raw
    if ($text -notmatch "name=`"$name`"") { throw "No setting $name in vera_module1.sty" }
    $text -replace "(name=`"$name`" value=`")[^`"]*", "`${1}$value" | Set-Content $sty -NoNewline
}

$vera = (git -C $Vera log -1 --format='%h %s')
Write-Host "Building VERA $vera with $Radiant$(if ($BusTiming) { ', with the bus timing constraints' })$(if ($Seed -gt 0) { ", placement seed $Seed" })$(if ($Set) { ", with $($Set -join ', ')" })"
$impl = Join-Path $fpga 'impl'
$log = Join-Path $fpga 'build.log'
for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
    Remove-Item -Recurse -Force $impl -ErrorAction SilentlyContinue
    Start-Process -FilePath $radiantc -ArgumentList 'build.tcl' -WorkingDirectory $fpga -RedirectStandardOutput $log -Wait -WindowStyle Hidden
    if (Test-Path (Join-Path $impl $(if ($Quick) { 'vera_module_impl.mrp' } else { 'vera_module_impl.bin' }))) { break }
    if (-not (Select-String -Path $log -Pattern 'unrouted' -Quiet) -or $attempt -eq $Attempts) { throw "The build failed, see $log" }
    Write-Host "Place and route left a connection unrouted, trying again ($($attempt + 1) of $Attempts)"
}
# a real Python: not the Microsoft Store placeholder; OSS CAD Suite comes with one, and WSL will do
if (-not $Python) {
    $Python = @('py', 'python3', 'python') | ForEach-Object { Get-Command $_ -ErrorAction SilentlyContinue } |
        Where-Object { $_.Source -notlike '*\WindowsApps\*' } | Select-Object -First 1 -ExpandProperty Source
}
if (-not $Python -and (Test-Path 'C:\oss-cad-suite\lib\python3.exe')) { $Python = 'C:\oss-cad-suite\lib\python3.exe' }
$summary = Join-Path $PSScriptRoot 'summary.py'
$extra = @(); if ($Baseline) { $extra = @((Resolve-Path $Baseline).Path) }
if ($Python) { & $Python $summary $impl @extra }
else { wsl -e python3 (wsl -e wslpath -a ($summary -replace '\\', '/')) (wsl -e wslpath -a ($impl -replace '\\', '/')) @($extra | ForEach-Object { wsl -e wslpath -a ($_ -replace '\\', '/') }) }
if (-not $Quick) {
    & (Join-Path $PSScriptRoot 'stamp.ps1') (Join-Path $impl 'vera_module_impl.bin') -Vera $fpga
    Write-Host "Bitstream: $impl\vera_module_impl.bin"
}
