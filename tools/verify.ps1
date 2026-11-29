<#
  Differential test: runs the recompiled build and the pure interpreter headless with
  identical (deterministic) input and compares a per-frame hash of screen + all RAM.
  Any difference means the recompiled code diverged from SameBoy's interpreter.

  .\tools\verify.ps1 -Rom <your rom> [-Frames 6000] [-FuzzFrom 2400 -Seed 3]
#>
param(
    [Parameter(Mandatory)] [string] $Rom,
    [int] $Frames = 6000,
    [int] $FuzzFrom = -1,
    [int] $Seed = 1,
    [string] $Exe = "$PSScriptRoot\..\build\RugratsParis_cli.exe",
    [string] $Work = "$PSScriptRoot\..\work"
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $Work | Out-Null
$common = @("`"$Rom`"", '--headless', '--frames', "$Frames")
if ($FuzzFrom -ge 0) { $common += @('--fuzz-from', "$FuzzFrom", '--seed', "$Seed") }
$tag = "f$Frames-z$FuzzFrom-s$Seed"
$a = Start-Process -FilePath $Exe -ArgumentList ($common + @('--hash-log', "$Work\hash_rc_$tag.txt")) -WindowStyle Hidden -PassThru -RedirectStandardError "$Work\verify_rc_$tag.log"
$b = Start-Process -FilePath $Exe -ArgumentList ($common + @('--interp', '--hash-log', "$Work\hash_in_$tag.txt")) -WindowStyle Hidden -PassThru -RedirectStandardError "$Work\verify_in_$tag.log"
$a, $b | Wait-Process
Get-Content "$Work\verify_rc_$tag.log" | Write-Host
$x = Get-Content "$Work\hash_rc_$tag.txt"; $y = Get-Content "$Work\hash_in_$tag.txt"
for ($i = 0; $i -lt [Math]::Min($x.Count, $y.Count); $i++) {
    if ($x[$i] -ne $y[$i]) { Write-Host "MISMATCH: first differing frame $($i + 1) ($tag)"; exit 1 }
}
if ($x.Count -ne $y.Count) { Write-Host "MISMATCH: frame counts differ ($($x.Count) vs $($y.Count))"; exit 1 }
Write-Host "OK: $($x.Count) frames identical to the interpreter ($tag)"
