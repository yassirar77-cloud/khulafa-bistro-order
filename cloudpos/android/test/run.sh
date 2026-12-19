#!/bin/bash
# JVM test of the print bridge (socket printing + poll logic). Needs the org.json jar:
# usage: JSON_JAR=<path to org.json json-20240303.jar> cloudpos/android/test/run.sh
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=$(mktemp -d); trap 'rm -rf "$OUT"' EXIT
S=src/my/mejapos/till
javac -nowarn -cp "$JSON_JAR" -d "$OUT" $S/EscPosLan.java $S/Http.java $S/BridgeCore.java test/BridgeTest.java
java -cp "$OUT:$JSON_JAR" BridgeTest
