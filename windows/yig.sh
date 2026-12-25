#!/usr/bin/env bash
# Windows dasturini yig'adi va imzolaydi: windows/yig.sh  →  windows/chiqish/Azima.exe
# Yangi versiyada VERSIYA ni oshiring. Imzosiz faylni na sayt, na o'rnatilgan dastur qabul qiladi.
set -euo pipefail
VERSIYA=1.3
cd "$(dirname "$0")"
KALIT=${AZIMA_KALIT:-$HOME/azima-android-kalit}/windows.pem
[ -f "$KALIT" ] || { echo "Imzo kaliti topilmadi: $KALIT"; exit 1; }
[ "$(openssl rsa -in "$KALIT" -noout -modulus | cut -d= -f2)" = "$(tr -d '[:space:]' <../app/static/ilova/windows-kalit.txt)" ] || { echo "Kalit saytdagi ochiq kalitga mos emas"; exit 1; }
# TERM=dumb: eski dotnet yangi Kali terminalini o'qiy olmay to'xtaydi
TERM=dumb dotnet build . -c Release -v q -nologo -p:Version="$VERSIYA.0"
mkdir -p chiqish
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
openssl dgst -sha256 -sign "$KALIT" -out "$T/imzo" bin/Release/net48/Azima.exe
{ cat bin/Release/net48/Azima.exe "$T/imzo"; printf AZIMASIG; } >chiqish/Azima.exe
echo "Tayyor: windows/chiqish/Azima.exe ($VERSIYA)"
