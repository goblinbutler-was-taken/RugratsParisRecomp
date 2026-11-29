<#
.SYNOPSIS
  Builds Rugrats in Paris - The Movie (GBC) as a native Windows program from YOUR OWN ROM.

.DESCRIPTION
  1. configures CMake and builds the interpreter-only tracer
  2. uses the shipped code addresses (data\code-seeds.txt) - or, with -Retrace or for another ROM,
     runs the tracer headless (idle + scripted-random input) to discover the game's code
  3. runs tools/recomp.py: SM83 machine code -> C (written to generated/, never committed)
  4. builds RugratsParis.exe from the generated C + the SameBoy-based runtime
  5. writes build/RugratsParis.ini pointing at your ROM

  .\build.ps1 -Rom "D:\roms\Rugrats in Paris - The Movie (USA).gbc"
  .\build.ps1                 # reuses the ROM path from the last build
  .\build.ps1 -Verify         # also diff the result against the interpreter
  .\build.ps1 -Retrace        # rediscover the code by tracing instead of using data\code-seeds.txt
  .\build.ps1 -Rom <rom> -NoPrompt   # unattended (launchers): no prompts or windows,
                                     # exit code 0 only if build\RugratsParis.exe was produced

  Everything it needs (clang, SDL2, Ninja, CMake, Python) is downloaded into .tools\ with
  pinned SHA-256 hashes; nothing has to be installed and no admin rights are needed.
#>
param(
    [string] $Rom,
    [string] $ToolsDir = "$PSScriptRoot\.tools",
    [string] $CMake,
    [int] $TraceFrames = 40000,
    [int] $TraceSeeds = 4,
    [switch] $Verify,
    [switch] $SkipTrace,
    [switch] $Retrace,
    [switch] $NoPrompt
)
# native tools write warnings to stderr; failures are detected through $LASTEXITCODE
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$root = $PSScriptRoot
trap { Write-Host "build failed: $_" -ForegroundColor Red; exit 1 }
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
$need = 'llvm-mingw-20261117-ucrt-x86_64', 'SDL2-2.32.10', 'ninja-1.13.2', 'cmake-4.5.1-windows-x86_64', 'python-3.12.10-embed-amd64'
if ($need | Where-Object { -not (Test-Path "$ToolsDir\$_") }) { & "$root\tools\setup-tools.ps1" -ToolsDir $ToolsDir }
$llvm = (Resolve-Path "$ToolsDir\llvm-mingw-20261117-ucrt-x86_64").Path
$sdl = (Resolve-Path "$ToolsDir\SDL2-2.32.10\x86_64-w64-mingw32").Path
$ninja = (Resolve-Path "$ToolsDir\ninja-1.13.2\ninja.exe").Path
if (-not $CMake) { $CMake = (Resolve-Path "$ToolsDir\cmake-4.5.1-windows-x86_64\bin\cmake.exe").Path }
# bundled embeddable Python (a Microsoft Store Python would hide writes under %LOCALAPPDATA%)
$python = (Resolve-Path "$ToolsDir\python-3.12.10-embed-amd64\python.exe").Path
$env:PATH = "$llvm\bin;$(Split-Path $ninja);$env:SystemRoot\System32;$env:SystemRoot"
Write-Host "cmake:  $CMake`nclang:  $llvm`nSDL2:   $sdl`npython: $python"

# ---------- clock skew guard ----------
# Zip tools store local times; a kit zipped on a UTC machine and unpacked west of UTC
# gets files dated in the future, and ninja then regenerates forever
# ("build.ninja still dirty after 100 tries"). Clamp anything in the future to now.
$now = Get-Date
$skewed = 0
foreach ($dir in @($root) + @('runtime', 'tools', 'setup', 'cmake', 'data', 'third_party') | ForEach-Object { if ($_ -eq $root) { $_ } else { Join-Path $root $_ } }) {
    if (-not (Test-Path $dir)) { continue }
    $items = if ($dir -eq $root) { Get-ChildItem $dir -File -Force } else { Get-ChildItem $dir -Recurse -File -Force }
    foreach ($f in $items) { if ($f.LastWriteTime -gt $now) { $f.LastWriteTime = $now; $skewed++ } }
}
foreach ($inc in @("$sdl\..\include", "$sdl\include")) {
    if (Test-Path $inc) { Get-ChildItem $inc -Recurse -File | Where-Object { $_.LastWriteTime -gt $now } | ForEach-Object { $_.LastWriteTime = $now; $skewed++ } }
}
if ($skewed) { Write-Host "fixed $skewed file(s) dated in the future (zip time-zone skew)" }

# ---------- new kit over an old build ----------
# Release zips stamp every file with a fixed old date, so after unpacking a newer kit over
# an existing build\ the changed sources look OLDER than the objects and ninja would skip
# them. Fingerprint the sources; when they changed since the last build, touch them all.
$srcList = @('CMakeLists.txt', 'tools\recomp.py') | ForEach-Object { Get-Item (Join-Path $root $_) -ErrorAction SilentlyContinue }
foreach ($d in 'runtime', 'setup', 'cmake', 'third_party\SameBoy\Core') {
    if (Test-Path (Join-Path $root $d)) { $srcList += Get-ChildItem (Join-Path $root $d) -Recurse -File }
}
$sha256 = [Security.Cryptography.SHA256]::Create()
$fp = ($srcList | Sort-Object FullName | ForEach-Object {
    $_.FullName.Substring($root.Length) + ':' + (($sha256.ComputeHash([IO.File]::ReadAllBytes($_.FullName)) | ForEach-Object { $_.ToString('x2') }) -join '')
}) -join "`n"
$fp = (($sha256.ComputeHash([Text.Encoding]::UTF8.GetBytes($fp)) | ForEach-Object { $_.ToString('x2') }) -join '')
$fpFile = "$build\kit-sources.sha256"
if ((Test-Path $build) -and (-not (Test-Path $fpFile) -or (Get-Content $fpFile -Raw).Trim() -ne $fp)) {
    Write-Host "sources changed since the last build: rebuilding everything"
    foreach ($f in $srcList) { $f.LastWriteTime = $now }
}

# ---------- configure ----------
$seeds = "$root\data\code-seeds.txt"
$useSeeds = (Test-Path $seeds) -and -not $Retrace -and ($sha -eq $expectedSha1)
$cfg = @('-S', $root, '-B', $build, '-G', 'Ninja', "-DCMAKE_MAKE_PROGRAM=$ninja",
         "-DCMAKE_TOOLCHAIN_FILE=$root\cmake\llvm-mingw.cmake", "-DTOOLCHAIN_ROOT=$llvm",
         "-DSDL2_DIR_ROOT=$sdl", '-DCMAKE_BUILD_TYPE=Release')
New-Item -ItemType Directory -Force $covDir | Out-Null
if ($useSeeds) {
    Step 'Using the shipped code addresses (data\code-seeds.txt); pass -Retrace to trace instead'
    $covFiles = @($seeds)
}
else {
    Step 'Configuring and building the tracer'
    & $CMake $cfg 2>&1 | Out-Null
    if ($LASTEXITCODE) { throw 'CMake configure failed' }
    & $CMake --build $build --target RugratsParis_trace copy_sdl
    if ($LASTEXITCODE) { throw 'tracer build failed' }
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
}
foreach ($cp in @("$build\coverage-play.txt", $(if ($env:RECOMPLAUNCHER_DATA) { Join-Path $env:RECOMPLAUNCHER_DATA 'coverage-play.txt' }))) { if ($cp -and (Test-Path $cp)) { $covFiles += $cp } }
if (-not $covFiles) { throw 'no coverage files' }

# ---------- recompile ----------
Step 'Recompiling SM83 -> C'
& $python -I "$root\tools\recomp.py" $Rom "$root\generated" @covFiles --report "$work\recomp-report.txt"
if ($LASTEXITCODE) { throw 'recompiler failed' }

# ---------- build ----------
Step 'Building RugratsParis.exe'
& $CMake $cfg 2>&1 | Out-Null
if ($LASTEXITCODE) { throw 'CMake configure failed' }
& $CMake --build $build --target RugratsParis RugratsParis_cli copy_sdl
if ($LASTEXITCODE) { throw 'build failed' }
Set-Content -Path $ini -Value "rom=$Rom" -Encoding ASCII

if ($Verify) {
    Step 'Verifying against the interpreter'
    & "$root\tools\verify.ps1" -Rom $Rom -Frames 6000
    & "$root\tools\verify.ps1" -Rom $Rom -Frames 20000 -FuzzFrom 2400 -Seed 3
}
if (-not (Test-Path "$build\RugratsParis.exe")) { Write-Host 'build failed: RugratsParis.exe was not produced' -ForegroundColor Red; exit 1 }
Set-Content -Path $fpFile -Value $fp -Encoding ASCII
Step "Done: $build\RugratsParis.exe"
exit 0
