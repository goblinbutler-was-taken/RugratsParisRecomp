<#
  Downloads the build toolchain into a private folder (no installers, nothing system-wide):
    - llvm-mingw (clang for Windows, mingw-w64 target)  https://github.com/mstorsjo/llvm-mingw
    - SDL2 development package for mingw                https://github.com/libsdl-org/SDL
    - Ninja build tool                                  https://github.com/ninja-build/ninja
  Every download is checked against a pinned SHA-256 before it is extracted.

  .\tools\setup-tools.ps1 [-ToolsDir .tools]
#>
param([string] $ToolsDir = "$PSScriptRoot\..\.tools")
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$pkgs = @(
    @{ Url = 'https://github.com/mstorsjo/llvm-mingw/releases/download/20261117/llvm-mingw-20261117-ucrt-x86_64.zip'
       Sha = '4d002e330a0f703625aa5ccbc37e96f8f824413e163bfc7336774aabd2c3a412'; Dir = 'llvm-mingw-20261117-ucrt-x86_64' },
    @{ Url = 'https://github.com/libsdl-org/SDL/releases/download/release-2.32.10/SDL2-devel-2.32.10-mingw.zip'
       Sha = 'f15cff5fca62ec9381a016ef1d42a95c638cd72d2f226ba5781c76fe43dbd1ac'; Dir = 'SDL2-2.32.10' },
    @{ Url = 'https://github.com/ninja-build/ninja/releases/download/v1.13.2/ninja-win.zip'
       Sha = '07fc8261b42b20e71d1720b39068c2e14ffcee6396b76fb7a795fb460b78dc65'; Dir = 'ninja-1.13.2'; Sub = $true }
)
New-Item -ItemType Directory -Force "$ToolsDir\downloads" | Out-Null
$tar = "$env:SystemRoot\System32\tar.exe"
foreach ($p in $pkgs) {
    if (Test-Path "$ToolsDir\$($p.Dir)") { Write-Host "already present: $($p.Dir)"; continue }
    $file = Join-Path "$ToolsDir\downloads" (Split-Path $p.Url -Leaf)
    if (-not (Test-Path $file)) { Write-Host "downloading $($p.Url)"; Invoke-WebRequest $p.Url -OutFile $file -UseBasicParsing }
    $h = (Get-FileHash $file -Algorithm SHA256).Hash.ToLower()
    if ($h -ne $p.Sha) { Remove-Item $file; throw "SHA-256 mismatch for $file (got $h)" }
    $dest = $ToolsDir
    if ($p.Sub) { $dest = "$ToolsDir\$($p.Dir)"; New-Item -ItemType Directory -Force $dest | Out-Null }
    & $tar -xf $file -C $dest
    Write-Host "extracted $($p.Dir)"
}
