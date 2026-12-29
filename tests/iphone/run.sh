#!/bin/bash
# Teste l'enregistrement dans Photos sur un iPhone simulé (Mac avec Xcode requis).
set -euo pipefail
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
release=3.13-b14
curl -fsSL "https://github.com/beeware/Python-Apple-support/releases/download/$release/Python-3.13-iOS-support.${release#*-}.tar.gz" | tar xz -C "$work"

cp -R tests/iphone/essai_photos "$work/essai_photos"
cp docs/pellicule.py "$work/essai_photos/"
ffmpeg -v error -f lavfi -i testsrc2=s=1080x1920:r=30:d=3 -f lavfi -i sine=440:d=3 \
  -c:v libx264 -pix_fmt yuv420p -c:a aac -movflags +faststart "$work/essai_photos/essai.mp4"

python3 "$work/testbed" clone "$work/banc"
cp -R "$work/essai_photos" "$work/banc/iOSTestbed/app/"
plist="$work/banc/iOSTestbed/iOSTestbed-Info.plist"
plutil -insert NSPhotoLibraryAddUsageDescription -string "Test" "$plist"
plutil -insert NSPhotoLibraryUsageDescription -string "Test" "$plist"

device=$(xcrun simctl list devices available -j | python3 -c '
import json, sys
found = [(r, d) for r, ds in json.load(sys.stdin)["devices"].items() if "iOS" in r for d in ds if d["name"].startswith("iPhone")]
runtime, phone = max(found, key=lambda x: [int(n) for n in x[0].rsplit("iOS-", 1)[1].split("-")])
print(phone["udid"], phone["name"], runtime.rsplit(".", 1)[1], sep="|")')
IFS='|' read -r udid name runtime <<< "$device"
echo "Simulateur : $name ($runtime)"  # sans version, Xcode prend la plus récente : la même
xcrun simctl boot "$udid" || true
xcrun simctl bootstatus "$udid" -b

run() { python3 "$work/banc" run --simulator "$name" -- essai_photos "$@"; }
run --installe
xcrun simctl privacy "$udid" grant photos org.python.iOSTestbed
xcrun simctl privacy "$udid" grant photos-add org.python.iOSTestbed
run | tee "$work/sortie.txt"
grep -q PHOTOS_OK "$work/sortie.txt"
xcrun simctl openurl "$udid" photos-redirect:// && sleep 8
xcrun simctl io "$udid" screenshot "${CAPTURE:-$work/photos.png}"
