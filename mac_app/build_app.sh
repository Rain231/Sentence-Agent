#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_PATH="$PROJECT_ROOT/SentenceAgent.app"
CONTENTS="$APP_PATH/Contents"
MACOS_DIR="$CONTENTS/MacOS"
RESOURCES_DIR="$CONTENTS/Resources"

rm -rf "$APP_PATH"
mkdir -p "$MACOS_DIR" "$RESOURCES_DIR"

echo "编译 SentenceAgent.app…"
WORK_TMP="$(mktemp -d "${TMPDIR:-/tmp}/sentence-agent-build.XXXXXX")"
trap 'rm -rf "$WORK_TMP"' EXIT
MODULE_CACHE="$WORK_TMP/module-cache"
mkdir -p "$MODULE_CACHE"

swiftc -O \
  -module-cache-path "$MODULE_CACHE" \
  -framework AppKit \
  -framework WebKit \
  -o "$MACOS_DIR/SentenceAgent" \
  "$SCRIPT_DIR/SentenceAgentApp.swift"

cp "$SCRIPT_DIR/Info.plist" "$CONTENTS/Info.plist"

ICON_TMP="$WORK_TMP/icon"
mkdir -p "$ICON_TMP"
swift -module-cache-path "$MODULE_CACHE" \
  "$SCRIPT_DIR/make_icon.swift" "$ICON_TMP/AppIcon.png"
mkdir -p "$ICON_TMP/AppIcon.iconset"

make_icon() {
  local pixels="$1"
  local name="$2"
  sips -z "$pixels" "$pixels" "$ICON_TMP/AppIcon.png" \
    --out "$ICON_TMP/AppIcon.iconset/$name" >/dev/null
}

make_icon 16 icon_16x16.png
make_icon 32 icon_16x16@2x.png
make_icon 32 icon_32x32.png
make_icon 64 icon_32x32@2x.png
make_icon 128 icon_128x128.png
make_icon 256 icon_128x128@2x.png
make_icon 256 icon_256x256.png
make_icon 512 icon_256x256@2x.png
make_icon 512 icon_512x512.png
make_icon 1024 icon_512x512@2x.png

python3 "$SCRIPT_DIR/make_icns.py" \
  "$ICON_TMP/AppIcon.iconset" "$RESOURCES_DIR/AppIcon.icns"

codesign --force --deep --sign - "$APP_PATH" >/dev/null
touch "$APP_PATH"
echo "构建完成：$APP_PATH"
