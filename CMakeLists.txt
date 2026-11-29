cmake_minimum_required(VERSION 3.20)
project(RugratsParisRecomp C RC)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_EXTENSIONS ON)

set(SDL2_DIR_ROOT "" CACHE PATH "SDL2 mingw dev package arch folder (contains include/SDL2, lib, bin)")
set(GENERATED_DIR "${CMAKE_SOURCE_DIR}/generated" CACHE PATH "Folder with recompiled C output (from tools/recomp.py)")

set(SB "${CMAKE_SOURCE_DIR}/third_party/SameBoy")
file(READ "${SB}/version.mk" SB_VERSION_MK)
string(REGEX MATCH "VERSION := ([0-9.]+)" _ "${SB_VERSION_MK}")
set(SB_VERSION "${CMAKE_MATCH_1}")

# ---- SameBoy core (PPU, APU, timers, MBC, DMA, interpreter) ----
set(CORE_FILES apu camera cheats display gb joypad mbc memory printer random rewind rumble save_state sgb timing workboy)
set(CORE_SRC "")
foreach(f ${CORE_FILES})
    list(APPEND CORE_SRC "${SB}/Core/${f}.c")
endforeach()
# sm83_cpu.c is compiled through rc_bridge.c, which exposes its cycle helpers
list(APPEND CORE_SRC "${CMAKE_SOURCE_DIR}/runtime/rc_bridge.c")

set(COMMON_DEFS GB_INTERNAL GB_DISABLE_DEBUGGER GB_DISABLE_CHEAT_SEARCH
    _GNU_SOURCE _USE_MATH_DEFINES NDEBUG GB_VERSION="${SB_VERSION}" GB_COPYRIGHT_YEAR="2025")
set(COMMON_OPTS -O2 -Wno-everything)

add_library(sameboy_core STATIC ${CORE_SRC})
target_include_directories(sameboy_core PUBLIC "${SB}/Core" "${CMAKE_SOURCE_DIR}/runtime")
target_compile_definitions(sameboy_core PUBLIC ${COMMON_DEFS})
target_compile_options(sameboy_core PRIVATE ${COMMON_OPTS})

# ---- runtime (dispatcher + SDL frontend) ----
add_library(rc_runtime OBJECT runtime/rc_dispatch.c runtime/main.c runtime/tools.c runtime/text.c)
target_include_directories(rc_runtime PUBLIC "${SDL2_DIR_ROOT}/include/SDL2")
target_link_libraries(rc_runtime PUBLIC sameboy_core)
target_compile_options(rc_runtime PRIVATE -O2 -Wall -Wno-unused-function)

set(SDL_LIBS "${SDL2_DIR_ROOT}/lib/libSDL2main.a" "${SDL2_DIR_ROOT}/lib/libSDL2.dll.a")

# Interpreter-only build: used to trace the game for code discovery.
add_executable(RugratsParis_trace runtime/gen_empty.c)
target_link_libraries(RugratsParis_trace PRIVATE rc_runtime ${SDL_LIBS} gdi32 -static-libgcc)
target_link_options(RugratsParis_trace PRIVATE -mconsole)

# Interpreter edition: same frontend and tools, no recompiled game code. This is the
# only executable that may be redistributed (it contains no game code); releases ship it.
add_executable(RugratsParis_interp WIN32 runtime/gen_empty.c)
target_link_libraries(RugratsParis_interp PRIVATE rc_runtime ${SDL_LIBS} gdi32 -static-libgcc)

# Recompiled build (needs generated/ from tools/recomp.py, built from your own ROM).
file(GLOB GEN_SRC "${GENERATED_DIR}/*.c")
if(GEN_SRC)
    add_library(rc_game OBJECT ${GEN_SRC})
    target_link_libraries(rc_game PUBLIC sameboy_core)
    target_compile_options(rc_game PRIVATE -O2 -Wno-everything)
    add_executable(RugratsParis WIN32 $<TARGET_OBJECTS:rc_game>)
    target_link_libraries(RugratsParis PRIVATE rc_runtime ${SDL_LIBS} gdi32)
    # console variant of the same build, for headless tests and logs
    add_executable(RugratsParis_cli $<TARGET_OBJECTS:rc_game>)
    target_link_libraries(RugratsParis_cli PRIVATE rc_runtime ${SDL_LIBS} gdi32)
    target_link_options(RugratsParis_cli PRIVATE -mconsole)
endif()
# Setup.exe: GUI around build.ps1 -NoPrompt (pick ROM, build, play). No game code.
add_executable(Setup WIN32 setup/setup.c setup/setup.rc)
target_compile_definitions(Setup PRIVATE UNICODE _UNICODE)
target_compile_options(Setup PRIVATE -O2 -Wall -Wno-unused-function)
target_link_options(Setup PRIVATE -municode -static)
target_link_libraries(Setup PRIVATE comctl32 comdlg32 shell32)

add_custom_target(copy_sdl ALL COMMAND ${CMAKE_COMMAND} -E copy_if_different
    "${SDL2_DIR_ROOT}/bin/SDL2.dll" "${CMAKE_BINARY_DIR}/SDL2.dll")
