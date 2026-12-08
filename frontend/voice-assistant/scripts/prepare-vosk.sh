#!/usr/bin/env bash
set -euo pipefail
out="$(realpath -m "${1:?output directory required}")"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$out"
# npm verifies registry package integrity; pin the browser API version.
(cd "$tmp" && npm pack vosk-browser@0.0.8 --ignore-scripts --silent)
tar -xzf "$tmp/vosk-browser-0.0.8.tgz" -C "$tmp"
test -s "$tmp/package/dist/vosk.js"
cp "$tmp/package/dist/vosk.js" "$out/vosk.js"
# Repackaged Spanish model, verified against published SHA-256.
model=vosk-model-small-es-0.42.tar.gz
curl --fail --location --retry 2 --max-time 180 "https://huggingface.co/Andesprit/vosk-small/resolve/main/$model" -o "$tmp/$model"
echo "357867a8d602f1ce7f605c8ccafadf42ab441e5b34c6b55ba3c65cdad2c28fa2  $tmp/$model" | sha256sum --check -
tar -tzf "$tmp/$model" > "$tmp/contents"
grep -Eq '(^|/)am/final.mdl$' "$tmp/contents"
grep -Eq '(^|/)conf/model.conf$' "$tmp/contents"
cp "$tmp/$model" "$out/$model"
if [ -f "$tmp/package/LICENSE" ]; then cp "$tmp/package/LICENSE" "$out/LICENSE-vosk-browser"; fi
printf '%s\n' 'vosk-browser 0.0.8 / Apache-2.0: https://github.com/ccoreilly/vosk-browser' 'Spanish model / Apache-2.0: https://alphacephei.com/vosk/models' 'Model archive: https://huggingface.co/Andesprit/vosk-small' > "$out/NOTICE.txt"
