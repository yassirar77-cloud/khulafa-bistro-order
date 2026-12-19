#!/bin/bash
# Build the MejaPOS Admin Android app (the owner dashboard). No Gradle needed.
# usage: SDK=<folder that holds the unzipped Android build tools and platform 35, at any depth>
#        KEYSTORE=<file> KEYPASS=<password> [KEYALIAS=mejapos] cloudpos/android-admin/build.sh <version code> <version name>
#   (or name them directly: BT=<build-tools folder with aapt2, d8, zipalign, apksigner>  JAR=<android.jar of platform 35>)
# Output: cloudpos/static/download/mejapos-admin.apk
set -euo pipefail
cd "$(dirname "$0")"
if [ -z "${BT:-}" ]; then
  A=$(find "$SDK" -type f -name aapt2 | sort | tail -1); BT=$(dirname "${A:?aapt2 not found under SDK=$SDK}")
fi
if [ -z "${JAR:-}" ]; then
  JAR=$(find "$SDK" -type f -path '*android-35*' -name android.jar | sort | tail -1); : "${JAR:?android-35 android.jar not found under SDK=$SDK}"
fi
VC="${1:-1}"; VN="${2:-1.0}"
if ! grep -q "APP_VERSION = \"$VN\"" src/my/mejapos/admin/AdminActivity.java; then
  echo "version name $VN differs from AdminActivity.APP_VERSION: change both together" >&2; exit 1
fi
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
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
"$BT/apksigner" sign --v4-signing-enabled false --ks "$KEYSTORE" --ks-key-alias "${KEYALIAS:-mejapos}" --ks-pass "pass:$KEYPASS" \
  --out ../static/download/mejapos-admin.apk "$OUT/aligned.apk"
"$BT/apksigner" verify ../static/download/mejapos-admin.apk
ls -la ../static/download/mejapos-admin.apk
