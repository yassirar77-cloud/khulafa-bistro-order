#!/bin/bash
# Build the Khulafa Cashier Android app (no Gradle needed).
# usage: SDK=<folder with android-35/ (build tools) and android-35 platform> KEYSTORE=<file> KEYPASS=<password> android/build.sh <version code> <version name>
# Output: static/download/khulafa-cashier.apk
set -euo pipefail
cd "$(dirname "$0")"
BT="$SDK/android-15"; JAR="$SDK/android-35/android.jar"
VC="${1:-1}"; VN="${2:-1.0}"
OUT=$(mktemp -d)
"$BT/aapt2" compile --dir res -o "$OUT/res.zip"
"$BT/aapt2" link -o "$OUT/base.apk" -I "$JAR" --manifest AndroidManifest.xml "$OUT/res.zip" --java "$OUT/gen" \
  --min-sdk-version 24 --target-sdk-version 35 --version-code "$VC" --version-name "$VN"
mkdir -p "$OUT/obj" "$OUT/dex"
javac -nowarn -Xlint:-options -source 1.8 -target 1.8 -bootclasspath "$JAR" -classpath "$BT/core-lambda-stubs.jar" \
  -d "$OUT/obj" $(find src "$OUT/gen" -name '*.java')
"$BT/d8" --release --min-api 24 --lib "$JAR" --output "$OUT/dex" $(find "$OUT/obj" -name '*.class')
cp "$OUT/base.apk" "$OUT/unsigned.apk"
(cd "$OUT/dex" && zip -q -u "$OUT/unsigned.apk" classes.dex)
"$BT/zipalign" -p -f 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
mkdir -p ../static/download
"$BT/apksigner" sign --v4-signing-enabled false --ks "$KEYSTORE" --ks-pass "pass:$KEYPASS" --out ../static/download/khulafa-cashier.apk "$OUT/aligned.apk"
"$BT/apksigner" verify ../static/download/khulafa-cashier.apk
rm -rf "$OUT"
ls -la ../static/download/khulafa-cashier.apk
