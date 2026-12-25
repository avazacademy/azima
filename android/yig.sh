#!/usr/bin/env bash
# Azima APK ni yig'adi: android/yig.sh  →  android/chiqish/azima-<versiya>.apk
# Yangi versiyada KOD ni bittaga oshiring. Imzo kaliti bir xil qolishi shart, bo'lmasa telefon yangilanishni qabul qilmaydi.
set -euo pipefail
KOD=1 VERSIYA=1.0
cd "$(dirname "$0")"
SDK=${ANDROID_HOME:-$HOME/Android/Sdk} BT=$SDK/build-tools/35.0.0 JAR=$SDK/platforms/android-35/android.jar
KALIT=${AZIMA_KALIT:-$HOME/azima-android-kalit}
if [ ! -f "$KALIT/azima.jks" ]; then
  [ -t 0 ] || [ "${YANGI_KALIT:-}" = 1 ] || { echo "Imzo kaliti topilmadi: $KALIT"; exit 1; }
  umask 077; mkdir -p "$KALIT"; openssl rand -hex 20 >"$KALIT/parol.txt"
  keytool -genkeypair -keystore "$KALIT/azima.jks" -alias azima -keyalg RSA -keysize 3072 -validity 10950 \
    -storepass:file "$KALIT/parol.txt" -dname "CN=Azima" >/dev/null 2>&1
fi
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; mkdir -p chiqish "$T/cls"
"$BT/aapt2" compile --dir res -o "$T/res.zip"
"$BT/aapt2" link -o "$T/a.apk" -I "$JAR" --manifest AndroidManifest.xml --java "$T/gen" --min-sdk-version 24 --target-sdk-version 35 \
  --version-code $KOD --version-name $VERSIYA "$T/res.zip"
javac -nowarn -Xlint:-options --release 11 -cp "$JAR" -d "$T/cls" $(find src "$T/gen" -name '*.java')
"$BT/d8" --release --min-api 24 --lib "$JAR" --output "$T" $(find "$T/cls" -name '*.class')
(cd "$T" && zip -q a.apk classes.dex)
"$BT/zipalign" -f -p 4 "$T/a.apk" "$T/b.apk"
"$BT/apksigner" sign --ks "$KALIT/azima.jks" --ks-key-alias azima --ks-pass "file:$KALIT/parol.txt" --out "chiqish/azima-$VERSIYA.apk" "$T/b.apk"
rm -f chiqish/*.idsig
"$BT/apksigner" verify "chiqish/azima-$VERSIYA.apk"
ls -lh "$PWD/chiqish/azima-$VERSIYA.apk"
