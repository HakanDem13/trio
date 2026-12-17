#!/usr/bin/env bash
# Creates ~/Applications/Trio.app that starts Trio from this folder.
# Usage: bash scripts/make-mac-app.sh
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
BIN="$HERE/.venv/bin/trio-app"
APP="$HOME/Applications/Trio.app"

if [[ ! -x "$BIN" ]]; then
  echo "Önce kurulum: cd \"$HERE\" && uv sync --extra mac" >&2
  exit 1
fi

mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Trio</string>
  <key>CFBundleDisplayName</key><string>Trio</string>
  <key>CFBundleIdentifier</key><string>local.trio.app</string>
  <key>CFBundleVersion</key><string>0.4.0</string>
  <key>CFBundleShortVersionString</key><string>0.4.0</string>
  <key>CFBundleExecutable</key><string>Trio</string>
  <key>CFBundleIconFile</key><string>Trio</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppleEventsUsageDescription</key><string>Trio, giriş komutlarını Terminal'de açmak için Terminal'i kullanır.</string>
</dict>
</plist>
PLIST

cp "$HERE/scripts/assets/Trio.icns" "$APP/Contents/Resources/Trio.icns"

cat > "$APP/Contents/MacOS/Trio" <<LAUNCH
#!/bin/bash
# Finder'dan açılan uygulamalar kısa bir PATH ile başlar; CLI'ların bulunduğu klasörleri ekle.
export PATH="\$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:\$PATH"
# Claude Code telemetrisini yalnızca Trio'nun başlattığı Claude süreçleri için kapatmak istersen:
# export DISABLE_TELEMETRY=1
# export DISABLE_ERROR_REPORTING=1
LOG="\$HOME/Library/Logs/Trio.log"
exec "$BIN" >>"\$LOG" 2>&1
LAUNCH
chmod +x "$APP/Contents/MacOS/Trio"

touch "$APP"   # Finder simgeyi yenilesin
echo "Hazır: $APP"
echo "Launchpad'de veya Finder > Uygulamalar (kullanıcı) içinde 'Trio' olarak görünür."
echo "Kayıtlar: ~/Library/Logs/Trio.log"
