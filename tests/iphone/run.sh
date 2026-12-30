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
# Des formats que Photos refuse, rendus lisibles par le moteur : VP9 converti par Apple, HEVC réétiqueté.
mkdir "$work/essai_photos/adaptees"
source=(-v error -f lavfi -i testsrc2=s=720x1280:r=30:d=3 -f lavfi -i sine=440:d=3 -pix_fmt yuv420p)
ffmpeg "${source[@]}" -c:v libvpx-vp9 -deadline realtime -cpu-used 8 -c:a libopus "$work/VP9.webm"
ffmpeg "${source[@]}" -c:v libx265 -x265-params log-level=error -tag:v hev1 -c:a aac "$work/HEVC.mp4"
ffmpeg "${source[@]}" -an -c:v libx264 -f mpegts "$work/Muette.ts"
for file in "$work"/{VP9.webm,HEVC.mp4,Muette.ts}; do
  title=$(basename "${file%.*}")
  python3 -c 'import pathlib, sys; sys.path.insert(0, "docs"); import pellicule
print(pellicule.fit_for_photos(pathlib.Path(sys.argv[1])))' "$file" | tail -1 | tr '\r' '\n' | tail -1
  mv "$work/$title-photos.mp4" "$work/essai_photos/adaptees/$title.mp4"
done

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

captures="${CAPTURES:-$work}"
data="$HOME/Library/Developer/CoreSimulator/Devices/$udid/data"
run() { python3 -u "$work/banc" run --simulator "$name" -- essai_photos "$@"; }

# 1. Le droit d'ajouter, sans le droit de lire : comme sur l'iPhone. Deux lancements de l'app.
run --installe
xcrun simctl privacy "$udid" grant photos-add org.python.iOSTestbed
for launch in 1 2; do
  run | tee "$work/sortie.txt"
  grep -q PHOTOS_OK "$work/sortie.txt"
done
each=("Été l'essai 1.mp4:$work/essai_photos/essai.mp4" "Deuxième.mp4:$work/essai_photos/essai.mp4")
for title in VP9 HEVC Muette; do each+=("$title.mp4:$work/essai_photos/adaptees/$title.mp4"); done
python3 tests/iphone/phototheque.py "$data" "${each[@]}" "${each[@]}"
xcrun simctl openurl "$udid" photos-redirect:// && sleep 12
xcrun simctl io "$udid" screenshot "$captures/photos.png"

# 2. La vraie demande d'autorisation d'iOS, photographiée. En dernier : sans réponse, elle reste affichée.
xcrun simctl privacy "$udid" reset photos-add org.python.iOSTestbed
run --alerte | while IFS= read -r line; do
  echo "$line"
  case "$line" in *"Test Case"*started*)
    (sleep 10; xcrun simctl io "$udid" screenshot "$captures/alerte.png") & ;;
  esac
done
