#!/bin/bash
# Makes items.txt (how much wear each item takes, and the colour of each potion) from Mojang's server file, needed only when a new Minecraft version adds tools, armor or potions.
# Usage: itemdata/build.sh server.jar   (26.1 or newer, with the JDK that version needs)
set -e
HERE="$(cd "$(dirname "$0")" && pwd -P)"
JAR="$(realpath "$1")"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cd "$WORK"
unzip -qo "$JAR"
CP="$(find "$WORK/META-INF/versions" "$WORK/META-INF/libraries" -name '*.jar' | paste -sd:)"
javac -cp "$CP" -d "$WORK/out" "$HERE/Dump.java"
java -DbundlerMainClass=net.minecraft.data.Main -jar "$JAR" --reports >/dev/null 2>&1
{
  grep -r '"minecraft:max_damage"' generated/reports/minecraft/components/item | sed -E 's#.*/([a-z0-9_]+)\.json:[^0-9]*([0-9]+).*#wear \1 \2#'
  java -cp "$WORK/out:$CP" Dump 2>&1 | grep -oE 'potion [a-z0-9_]+ [0-9a-f]{6}$'
} | sort > "$HERE/items.txt"
wc "$HERE/items.txt"
