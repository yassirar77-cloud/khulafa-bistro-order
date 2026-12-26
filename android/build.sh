#!/bin/bash
# Build the cashier Android app (no Gradle needed). One source, two apps:
#   (default)      Khulafa Cashier, package com.khulafa.cashier   -> static/download/khulafa-cashier.apk
#   FLAVOR=aisha   Aisha Cashier,   package my.binaapp.aishacashier -> static/download/aisha-cashier.apk
#                  (for restaurants that subscribe: asks for the restaurant code, shows nothing of Khulafa)
# usage: [FLAVOR=aisha] SDK=<folder with android-15/ (build tools 35) and android-35/ (platform)> KEYSTORE=<file> KEYPASS=<password> \
#        android/build.sh <version code> <version name>
# Each app has its own signing key. Keep it: a new version signed with another key cannot replace the installed app.
set -euo pipefail
cd "$(dirname "$0")"
BT="$SDK/android-15"; JAR="$SDK/android-35/android.jar"
VC="${1:-1}"; VN="${2:-1.0}"
FLAVOR="${FLAVOR:-}"
NAME=khulafa-cashier
OUT=$(mktemp -d)
cp -r res "$OUT/res"; cp -r src "$OUT/src"; cp AndroidManifest.xml "$OUT/"
if [ "$FLAVOR" = aisha ]; then
  NAME=aisha-cashier
  cp -r flavors/aisha/res/. "$OUT/res/"
  # Nothing inside this app carries Khulafa's name: package, class paths and internal names are renamed.
  mkdir -p "$OUT/src/my/binaapp" && mv "$OUT/src/com/khulafa/cashier" "$OUT/src/my/binaapp/aishacashier"
  sed -i 's/com\.khulafa\.cashier/my.binaapp.aishacashier/g; s/Khulafa/Aisha/g; s/khulafa/aisha/g' \
    "$OUT/AndroidManifest.xml" "$OUT"/src/my/binaapp/aishacashier/*.java
fi
"$BT/aapt2" compile --dir "$OUT/res" -o "$OUT/res.zip"
"$BT/aapt2" link -o "$OUT/base.apk" -I "$JAR" --manifest "$OUT/AndroidManifest.xml" "$OUT/res.zip" --java "$OUT/gen" \
  --min-sdk-version 24 --target-sdk-version 35 --version-code "$VC" --version-name "$VN"
mkdir -p "$OUT/obj" "$OUT/dex"
javac -nowarn -Xlint:-options -source 1.8 -target 1.8 -bootclasspath "$JAR" -classpath "$BT/core-lambda-stubs.jar" \
  -d "$OUT/obj" $(find "$OUT/src" "$OUT/gen" -name '*.java')
"$BT/d8" --release --min-api 24 --lib "$JAR" --output "$OUT/dex" $(find "$OUT/obj" -name '*.class')
cp "$OUT/base.apk" "$OUT/unsigned.apk"
(cd "$OUT/dex" && zip -q -u "$OUT/unsigned.apk" classes.dex)
"$BT/zipalign" -p -f 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
mkdir -p ../static/download
"$BT/apksigner" sign --v4-signing-enabled false --ks "$KEYSTORE" --ks-pass "pass:$KEYPASS" --out "../static/download/$NAME.apk" "$OUT/aligned.apk"
"$BT/apksigner" verify "../static/download/$NAME.apk"
rm -rf "$OUT"
ls -la "../static/download/$NAME.apk"
