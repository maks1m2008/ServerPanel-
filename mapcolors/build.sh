#!/bin/bash
# Makes colors.txt from Mojang's server file, needed only when a new Minecraft version adds blocks.
# Usage: mapcolors/build.sh server.jar   (26.1 or newer, with the JDK that version needs)
set -e
HERE="$(cd "$(dirname "$0")" && pwd -P)"
JAR="$(realpath "$1")"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cd "$WORK"
unzip -qo "$JAR"
CP="$(find "$WORK/META-INF/versions" "$WORK/META-INF/libraries" -name '*.jar' | paste -sd:)"
javac -cp "$CP" -d "$WORK/out" "$HERE/Dump.java"
java -cp "$WORK/out:$CP" Dump 2>&1 | grep -oE '[0-9a-f]{6} [a-z0-9_ ]+$' > "$HERE/colors.txt"
wc "$HERE/colors.txt"
