<#
.SYNOPSIS
  Builds Rugrats in Paris - The Movie (GBC) as a native Windows program from YOUR OWN ROM.

.DESCRIPTION
  1. configures CMake and builds the interpreter-only tracer
  2. runs the tracer headless (idle + scripted-random input) to discover the game's code
  3. runs tools/recomp.py: SM83 machine code -> C (written to generated/, never committed)
  4. builds RugratsParis.exe from the generated C + the SameBoy-based runtime
  5. writes build/RugratsParis.ini pointing at your ROM

  .\build.ps1 -Rom "D:\roms\Rugrats in Paris - The Movie (USA).gbc"
  .\build.ps1                 # reuses the ROM path from the last build
  .\build.ps1 -Verify         # also diff the result against the interpreter
#>
param(
    [string] $Rom,
    [string] $ToolsDir = "$PSScriptRoot\.tools",
    [string] $CMake,
    [int] $TraceFrames = 40000,
    [int] $TraceSeeds = 4,
    [switch] $Verify,
    [switch] $SkipTrace
)
# native tools write warnings to stderr; failures are detected through $LASTEXITCODE
$ErrorActionPreference = 'Continue'
$root = $PSScriptRoot
$build = "$root\build"
$work = "$root\work"
$covDir = "$work\coverage"
$expectedSha1 = 'f4cdc771299e9e6539443a9c9d62d3842877e618'   # Rugrats in Paris - The Movie (USA) [GBC]

function Step($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

# ---------- ROM ----------
$ini = "$build\RugratsParis.ini"
if (-not $Rom -and (Test-Path $ini)) {
    $Rom = (Get-Content $ini | Where-Object { $_ -like 'rom=*' } | Select-Object -First 1) -replace '^rom=', ''
}
if (-not $Rom -or -not (Test-Path -LiteralPath $Rom)) { Write-Error -ErrorAction Stop "Pass -Rom <path to your Rugrats in Paris - The Movie (USA) .gbc dump>" }
$Rom = (Resolve-Path -LiteralPath $Rom).Path
$sha = ([Security.Cryptography.SHA1]::Create().ComputeHash([IO.File]::ReadAllBytes($Rom)) | ForEach-Object { $_.ToString('x2') }) -join ''
if ($sha -ne $expectedSha1) {
    Write-Warning "ROM SHA-1 is $sha, expected $expectedSha1 (USA release). Other revisions are untested."
}

# ---------- tools ----------
Step 'Locating tools'
if (-not (Test-Path "$ToolsDir\llvm-mingw-20261117-ucrt-x86_64")) { & "$root\tools\setup-tools.ps1" -ToolsDir $ToolsDir }
$llvm = (Resolve-Path "$ToolsDir\llvm-mingw-20261117-ucrt-x86_64").Path
$sdl = (Resolve-Path "$ToolsDir\SDL2-2.32.10\x86_64-w64-mingw32").Path
$ninja = "$ToolsDir\ninja-1.13.2\ninja.exe"
if (-not (Test-Path $ninja)) { & "$root\tools\setup-tools.ps1" -ToolsDir $ToolsDir }
if (-not $CMake) {
    $cands = @()
    $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    if (Test-Path $vswhere) {
        foreach ($vs in (& $vswhere -all -products * -property installationPath)) {
            $cands += "$vs\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"
        }
    }
    $cands += "$env:ProgramFiles\CMake\bin\cmake.exe"
    $cands += (Get-Command cmake.exe -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notmatch 'msys|devkitPro|cygwin' }).Source
    $CMake = $cands | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
if (-not $CMake) { throw 'CMake not found. Install CMake (or Visual Studio with the CMake component), or pass -CMake <path to cmake.exe>.' }
$python = (Get-Command py.exe, python.exe, python3.exe -ErrorAction SilentlyContinue | Where-Object { $_.Source -notmatch 'msys|devkitPro|cygwin' } | Select-Object -First 1).Source
if (-not $python) { throw 'Python 3 not found (needed for tools/recomp.py).' }
$env:PATH = "$llvm\bin;$(Split-Path $ninja);$env:SystemRoot\System32;$env:SystemRoot"
Write-Host "cmake:  $CMake`nclang:  $llvm`nSDL2:   $sdl`npython: $python"

# ---------- configure + tracer ----------
Step 'Configuring and building the tracer'
$cfg = @('-S', $root, '-B', $build, '-G', 'Ninja', "-DCMAKE_MAKE_PROGRAM=$ninja",
         "-DCMAKE_TOOLCHAIN_FILE=$root\cmake\llvm-mingw.cmake", "-DTOOLCHAIN_ROOT=$llvm",
         "-DSDL2_DIR_ROOT=$sdl", '-DCMAKE_BUILD_TYPE=Release')
& $CMake $cfg 2>&1 | Out-Null
if ($LASTEXITCODE) { throw 'CMake configure failed' }
& $CMake --build $build --target RugratsParis_trace copy_sdl
if ($LASTEXITCODE) { throw 'tracer build failed' }

# ---------- trace ----------
New-Item -ItemType Directory -Force $covDir | Out-Null
if (-not $SkipTrace) {
    Step "Tracing the game headless (idle + $TraceSeeds input-fuzz runs of $TraceFrames frames)"
    $exe = "$build\RugratsParis_trace.exe"
    $jobs = @()
    $jobs += Start-Process -FilePath $exe -WindowStyle Hidden -PassThru -RedirectStandardError "$covDir\idle.log" `
        -ArgumentList @("`"$Rom`"", '--headless', '--frames', '6000', '--coverage', "`"$covDir\idle.txt`"")
    foreach ($s in 1..$TraceSeeds) {
        $jobs += Start-Process -FilePath $exe -WindowStyle Hidden -PassThru -RedirectStandardError "$covDir\fuzz$s.log" `
            -ArgumentList @("`"$Rom`"", '--headless', '--frames', "$TraceFrames", '--fuzz-from', '2400', '--seed', "$s",
                            '--coverage', "`"$covDir\fuzz$s.txt`"")
    }
    $jobs | Wait-Process
}
$covFiles = @(Get-ChildItem $covDir -Filter *.txt | ForEach-Object FullName)
if (Test-Path "$build\coverage-play.txt") { $covFiles += "$build\coverage-play.txt" }
if (-not $covFiles) { throw 'no coverage files' }

# ---------- recompile ----------
Step 'Recompiling SM83 -> C'
& $python "$root\tools\recomp.py" $Rom "$root\generated" @covFiles --report "$work\recomp-report.txt"
if ($LASTEXITCODE) { throw 'recompiler failed' }

# ---------- build ----------
Step 'Building RugratsParis.exe'
& $CMake $cfg 2>&1 | Out-Null
& $CMake --build $build
if ($LASTEXITCODE) { throw 'build failed' }
Set-Content -Path $ini -Value "rom=$Rom" -Encoding ASCII

if ($Verify) {
    Step 'Verifying against the interpreter'
    & "$root\tools\verify.ps1" -Rom $Rom -Frames 6000
    & "$root\tools\verify.ps1" -Rom $Rom -Frames 20000 -FuzzFrom 2400 -Seed 3
}
Step "Done: $build\RugratsParis.exe"
