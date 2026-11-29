# Rugrats in Paris: The Movie, recompiled

A **static recompilation** of the Game Boy Color game *Rugrats in Paris: The Movie* (THQ / Software Creations, 2000) into native C. It runs as a Windows program built from **your own ROM**.

![Title screen, the Reptar-bot factory stage and the plane stage running in the recompiled build](docs/screenshots.png)

The game's SM83 machine code is translated to C ahead of time and compiled with clang. [SameBoy](https://github.com/LIJI32/SameBoy)'s core provides the Game Boy Color hardware: picture processor, sound, timers, DMA and cartridge mapper. SameBoy is one of the most accurate GBC emulators available. The recompiled code drives that hardware with the same bus accesses at the same clock cycles as a real CPU. Every build can be checked **frame by frame against SameBoy's interpreter**, and the two have to match exactly.

> **No game data is in this repository.** No ROM, no graphics, no generated code. You need your own legally obtained copy of the US cartridge dump. The build reads it locally, and everything derived from it stays on your machine (`generated/`, `work/` and `build/` are git-ignored).

---

## Status

| | |
|---|---|
| Boots to the title screen in a window | ✅ |
| Full-speed gameplay (menus, minigames, Reptar-bot stages, plane stage) | ✅ |
| Recompiled output identical to the interpreter (screen + all RAM, every frame) | ✅ 6,000 idle frames + 20,000 and 30,000 frames of randomised play |
| Share of traced ROM instructions that are recompiled | **100 %** (22,476 instructions, 5,146 blocks) |
| Interpreter fallback for anything not recompiled | ✅ logs it so the next build covers it |
| Keyboard + game controller, integer-scaled window, fullscreen, fast-forward | ✅ |
| Audio | ✅ |
| Saves | Not needed: the cartridge has no save RAM (the game uses passwords) |

What still runs in the interpreter: the boot ROM; `HALT`/`STOP` (they do nothing between interrupts); the game's OAM-DMA routine, which it copies to HRAM and so isn't ROM code; and any ROM path the code discovery hasn't seen yet. In a 30,000-frame random-input run that last group came to 137 dispatches.

## Building

Requirements (Windows 10/11, x64):

* **Your ROM**: `Rugrats in Paris - The Movie (USA)` for Game Boy Color, SHA-1 `f4cdc771299e9e6539443a9c9d62d3842877e618`.
* **CMake** 3.20+: either standalone CMake, or Visual Studio with its CMake component (found automatically).
* **Python 3** (runs the recompiler).
* Git, to clone with the SameBoy submodule.

The compiler (llvm-mingw clang), SDL2 and Ninja are downloaded by the build into `.tools/`. Every download is checked against a pinned SHA-256, and nothing is installed system-wide.

```powershell
git clone --recursive https://github.com/trevynmace/RugratsParisRecomp.git
cd RugratsParisRecomp
.\build.ps1 -Rom "D:\path\to\Rugrats in Paris - The Movie (USA).gbc"
.\build\RugratsParis.exe
```

The first build takes a couple of minutes: a minute or two of headless tracing, a few seconds of recompiling and about a minute of compiling. Later `.\build.ps1` runs reuse the ROM path saved in `build\RugratsParis.ini`. Add `-Verify` to finish with the differential test against the interpreter.

## Controls

| Game Boy | Keyboard | Controller |
|---|---|---|
| D-pad | Arrow keys | D-pad / left stick |
| A | X | A |
| B | Z | B / X |
| Start | Enter | Start |
| Select | Backspace / Right Shift | Back |
| Fast-forward (toggle) | Tab | |
| Fullscreen | F11 / Alt+Enter | |
| Quit | Esc | |

## How it works

```
 your ROM ──► tracer (SameBoy interpreter, headless, scripted + random input)
                 │  coverage: every ROM address executed, and which ones were jumped to
                 ▼
             tools/recomp.py  ── recursive-descent disassembly from those seeds,
                 │               bank-aware, SM83 → C, one function per block
                 ▼
             generated/*.c  (git-ignored, contains the game's code)
                 │
                 ▼
 RugratsParis.exe = generated C + runtime (dispatcher, SDL2 frontend)
                    + SameBoy core (PPU, APU, timers, DMA, MBC5, interpreter)
```

**1. Code discovery.** On the Game Boy, code and data are mixed and the game jumps through tables, so a plain disassembly misses code. The build first runs the game in an interpreter-only build (`RugratsParis_trace.exe`), headless at several times real-time speed. That includes an idle run through the attract mode and credits, plus several runs of random input that reach the menus, minigames and stages. Each run records every ROM address the CPU executed, together with the active MBC5 bank, and marks the ones it reached by a jump. Those become the seeds. `recomp.py` then follows control flow statically from the seeds and the interrupt and `RST` vectors to find more code. It also tracks simple `ld a,N / ld ($2000),a` bank switches to resolve far calls.

**2. Recompiler.** Each *block* is a run of instructions at a given (bank, address), and becomes a C function. A block ends at an unconditional jump, call, return or another block's entry. Because ROM never changes, a block is a correct translation of its bytes however it was found; discovery only decides how much is covered. Each instruction is emitted as calls to small inline helpers. These mirror SameBoy's `sm83_cpu.c` M-cycle by M-cycle: opcode fetch, operand fetch, the read/write timing including SameBoy's write-conflict handling, and the internal cycles. Self-loops become `goto`s, and flags are computed exactly as SameBoy computes them. `EI` is compiled with its one-instruction delay. After each instruction the code checks for a pending interrupt. Code running from a switchable bank checks after a write whether the bank changed under it.

**3. Runtime.** A dispatcher looks up the function for `(current bank, PC)` in a direct table and runs it. Interrupt entry, `HALT`, `STOP`, the boot ROM, code in RAM and unknown addresses go to SameBoy's own interpreter, one instruction at a time. Control returns to recompiled code as soon as it reaches a known block. SameBoy also paces the game to real time. The frontend is SDL2: a window with integer scaling and colour correction, audio, keyboard and controller.

**4. Coverage feedback.** Any ROM code the interpreter had to run while you play is appended to `build/coverage-play.txt`. The next `.\build.ps1` feeds it to the recompiler, so coverage grows as you play.

**5. Differential verification.** `tools/verify.ps1` runs the recompiled build and the pure interpreter (`--interp`) with identical deterministic input. It compares an FNV hash of the framebuffer plus all WRAM and HRAM after every frame. `--steplog` with `tools/stepdiff.py` finds the first block whose CPU state or cycle count differs from the interpreter. That's how the remaining timing bugs were found: a conditional `RET` charged one M-cycle too many, and the `EI`-while-IME-already-on case.

## Command line

```
RugratsParis.exe [rom.gbc] [options]
  --interp             everything through the interpreter (reference mode)
  --headless           no window/audio, run as fast as possible
  --frames N           quit after N frames
  --screenshot FILE    save the last frame as BMP (with --every N: FILE_<frame>.bmp every N frames)
  --hash-log FILE      per-frame hash of screen + RAM (for diffing runs)
  --coverage FILE      write the ROM addresses the interpreter executed (recompiler input)
  --input FILE         scripted input, lines of "<frame> <BUTTONS>", e.g. "3000 START" / "3010 -"
  --fuzz-from N        random input from frame N (deterministic, --seed N)
  --steplog FILE       log CPU state at every step between --steplog-from/--steplog-to frames
  --scale N            initial window scale (default 4)
```

`RugratsParis_cli.exe` is the same program as a console app, for logs and headless runs.

## Repository layout

```
build.ps1               one-command build (tools → trace → recompile → compile)
tools/recomp.py         the SM83 → C static recompiler
tools/verify.ps1        recompiled-vs-interpreter differential test
tools/stepdiff.py       finds the first diverging block in two step logs
tools/setup-tools.ps1   fetches llvm-mingw, SDL2 and Ninja (pinned SHA-256)
runtime/rc_runtime.h    helpers the generated code calls (cycle-exact bus access, ALU)
runtime/rc_bridge.c     builds SameBoy's interpreter and exposes its cycle_write()
runtime/rc_dispatch.c   block dispatcher, interpreter fallback, coverage logging
runtime/main.c          SDL2 frontend + headless/test modes
runtime/cgb_boot.h      SameBoy's open-source CGB boot ROM (MIT), not Nintendo's
third_party/SameBoy     git submodule, v1.0.5
```

## Known gaps

* Code paths that neither the traces nor static analysis reached run in the interpreter until a play session logs them and you rebuild. They still run correctly, just interpreted.
* Code that crosses the boundary between banks, or between the fixed and switchable regions, is handed to the interpreter at that point.
* If the cartridge bank changes while code runs from the switchable bank, the block exits and re-dispatches. That's correct, but not the fastest path.
* Windows x64 only for now. The runtime is portable C and SDL2, so Linux and macOS builds should be straightforward.
* No in-game menu yet: options are keyboard shortcuts and command-line flags.

## Roadmap

The recompiler works, so extras can be added on top of the game:

* **Debug and research tools:** tile and tilemap viewer, a collision-map overlay showing where the solid ground really is, sprite and hitbox overlay, and live RAM watch for position, speed and state.
* **Glitch hunting:** documented spots where the collision or the camera can break, with screenshots.
* **Cheats:** infinite energy, level select, timer freeze, moon jump and others, as code-level patches and RAM freezes.
* **Quality of life:** save states, rewind, turbo, remappable controls, screenshot key.
* **Widescreen:** render the extra map columns the game already has in VRAM beyond the 160-pixel window.

## Credits and legal

* **[SameBoy](https://github.com/LIJI32/SameBoy)** by Lior Halphon (MIT). Hardware emulation, interpreter and boot ROM.
* **[SDL2](https://libsdl.org)** (zlib). Window, audio and input.
* **[llvm-mingw](https://github.com/mstorsjo/llvm-mingw)** by Martin Storsjö. Compiler toolchain.
* Inspired by the wider static-recompilation scene, including N64Recomp and [gb-recompiled](https://github.com/arcanite24/gb-recompiled).

*Rugrats in Paris: The Movie* is © Paramount Pictures and Viacom International. Rugrats is a trademark of Viacom International and was created by Klasky Csupo. The game was published by THQ and developed by Software Creations. This project isn't affiliated with or endorsed by any of them. It contains no copyrighted game data, and you need your own copy of the game to use it.

The code in this repository is MIT licensed (see `LICENSE`). Third-party components keep their own licenses.
