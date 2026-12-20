<#
Puts VERA's version at the start of a bitstream's comment, as the official releases have it:

    FF 00 "VERA R48.0.1" 00 "Lattice" 00 ... FF ... 7E AA 99 7E

    synth\stamp.ps1 <bitstream.bin> [-Version 48.0.1] [-Vera <fpga folder>]

The version is read from VERSION_MAJOR/MINOR/BUILD in the fpga folder's source\top.v (the vera submodule's by default)
unless -Version gives it. A version already there is replaced. The FPGA skips everything before the sync word, so the
comment doesn't change what loads, but the image must still fit its 128K slot in the flash. veraflash shows it.
#>
param(
    [Parameter(Mandatory)][string]$Bin,
    [string]$Version,
    [string]$Vera
)
$ErrorActionPreference = 'Stop'

if (-not $Version) {
    if (-not $Vera) { $Vera = Join-Path (Split-Path -Parent $PSScriptRoot) 'vera\fpga' }
    $top = Get-Content (Join-Path $Vera 'source\top.v') -Raw
    $parts = 'MAJOR', 'MINOR', 'BUILD' | ForEach-Object {
        if ($top -notmatch "``define VERSION_$_\s+\d+'d(\d+)") { throw "No VERSION_$_ in top.v" }
        $Matches[1]
    }
    $Version = $parts -join '.'
}
$text = "VERA R$Version"

$bin = (Resolve-Path $Bin).Path
$bytes = [IO.File]::ReadAllBytes($bin)
if ($bytes.Length -lt 2 -or $bytes[0] -ne 0xff -or $bytes[1] -ne 0x00) { throw "$Bin doesn't start with a comment (FF 00)" }

# after FF 00: drop a version that's already there, then put ours first
$rest = 2
$first = [Text.Encoding]::ASCII.GetString($bytes, 2, [Math]::Min(6, $bytes.Length - 2))
if ($first.StartsWith('VERA R')) {
    $end = [Array]::IndexOf($bytes, [byte]0, 2)
    if ($end -lt 0) { throw "$Bin has an unterminated version" }
    $rest = $end + 1
}
$out = New-Object Collections.Generic.List[byte]
$out.AddRange([byte[]]@(0xff, 0x00))
$out.AddRange([Text.Encoding]::ASCII.GetBytes($text))
$out.Add(0)
$out.AddRange([byte[]]$bytes[$rest..($bytes.Length - 1)])
if ($out.Count -gt 128KB) { throw "With the version, $Bin is $($out.Count) bytes: more than a 128K flash slot" }
[IO.File]::WriteAllBytes($bin, $out.ToArray())
Write-Host "Version: $text"
