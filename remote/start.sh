#!/bin/bash
# Usage: ./start.sh [paper-jar-filename]   Works in any server folder.
DIR="$(cd "$(dirname "$0")" && pwd -P)"
SESSION_NAME="$(basename "$DIR")"
export LC_ALL=C.UTF-8   # without it Java 11 turns Cyrillic into ??? when started at boot
cd "$DIR" || exit 1

JAR="${1:-}"
if [ -z "$JAR" ]; then
  shopt -s nullglob; jars=(paper-*.jar); shopt -u nullglob
  if [ "${#jars[@]}" -ne 1 ]; then
    echo "Usage: ./start.sh <paper-jar-filename>"
    printf '%s\n' "${jars[@]}"
    exit 1
  fi
  JAR="${jars[0]}"
fi
[ -f "$JAR" ] || { echo "$JAR not found in $DIR"; exit 1; }

case "$JAR" in
  paper-1.1[2-6]|paper-1.1[2-6][.-]*) JAVA="$HOME/java11/bin/java" ;;
  paper-1.17*|paper-1.18*|paper-1.19*|paper-1.20*) JAVA=/usr/lib/jvm/java-21-openjdk-amd64/bin/java ;;
  *)           JAVA=/usr/lib/jvm/temurin-25-jdk-amd64/bin/java ;;
esac

# "sh -c" stands between screen and java: screen un-pauses its direct children,
# which would break the pause made by idle.py.
# DETACHED=1 (set by idle.py) starts it in the background.
exec screen ${DETACHED:+-dm} -S "$SESSION_NAME" \
  sh -c '"$@"; exit $?' sh "$JAVA" -Xmx2G -Xms2G -jar "$JAR" nogui
