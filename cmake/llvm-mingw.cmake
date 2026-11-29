# Cross-file for llvm-mingw (clang targeting x86_64-w64-mingw32). build.ps1 passes -DTOOLCHAIN_ROOT.
set(CMAKE_SYSTEM_NAME Windows)
set(TOOLCHAIN_ROOT "${CMAKE_CURRENT_LIST_DIR}/../.tools/llvm-mingw-20261117-ucrt-x86_64" CACHE PATH "llvm-mingw root")
set(CMAKE_C_COMPILER "${TOOLCHAIN_ROOT}/bin/x86_64-w64-mingw32-clang.exe")
set(CMAKE_RC_COMPILER "${TOOLCHAIN_ROOT}/bin/x86_64-w64-mingw32-windres.exe")