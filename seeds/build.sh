#!/bin/bash
# Rebuilds web/seeds.wasm. Only needed after changing seeds.c or taking a newer cubiomes for a new
# Minecraft version; ServerPanel.exe is built from the finished file.
# Needs: apt install clang lld wasi-libc libclang-rt-dev-wasm32 git (rt package may carry a version number)
set -e
HERE="$(cd "$(dirname "$0")" && pwd -P)"
COMMIT=c99af1afdb4e4a17300e8ee281fdf72f646dda01
SRC="${CUBIOMES:-}"
if [ -z "$SRC" ]; then
  SRC="$(mktemp -d)"; trap 'rm -rf "$SRC"' EXIT
  git clone -q https://github.com/xpple/cubiomes "$SRC"
  git -C "$SRC" checkout -q "$COMMIT"
fi
F="noise.c biomes.c layers.c biomenoise.c generator.c finders.c util.c"
cd "$SRC"
clang --target=wasm32-wasi -mexec-model=reactor -O3 -fwrapv -ffunction-sections -DNDEBUG -I. -I"$HERE" \
  -Wl,--gc-sections -Wl,--strip-all -Wl,-z,stack-size=1048576 $EXTRA $F "$HERE/seeds.c" -lm -o "$HERE/../web/seeds.wasm"
ls -l "$HERE/../web/seeds.wasm"
