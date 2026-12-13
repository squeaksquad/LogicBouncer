#!/bin/bash
# build.sh — Build, sign, notarize, and package Logic Bouncer
# Run from your project directory with venv active:
#   source ~/logic-bouncer-env/bin/activate
#   bash build.sh

set -e

TEAM_ID="H674XZA5GP"
# Pinned by SHA-1 hash: two "Developer ID Application: Bryan DiMaio" certs
# exist in the keychains, so the name alone is ambiguous to codesign.
# This is the newer cert (issued 2026-05-29, expires 2031-05-30).
SIGN_ID="${SIGN_ID:-4DBF22E41C477DA43E4CB4B3E48688C291AD0D0B}"
NOTARY_PROFILE="rew2mio-notary"
APP_NAME="LogicBouncer"
VERSION=$(python3 -c 'import re;print(re.search(r"__version__ = \"(.+?)\"", open("bouncer/__init__.py").read())[1])')
DMG_NAME="LogicBouncer-$VERSION"

echo "=== Step 1: Clean previous build ==="
rm -rf build dist

echo "=== Step 2: Copy icon ==="
ICON_SRC="$HOME/Downloads/LogicBouncer.app/Contents/Resources/AppIcon.icns"
if [ -f "$ICON_SRC" ]; then
    cp "$ICON_SRC" AppIcon.icns
    echo "  Icon copied from existing bundle."
else
    echo "  WARNING: AppIcon.icns not found at $ICON_SRC"
    echo "  Build will continue without a custom icon."
fi

echo "=== Step 3: PyInstaller build ==="
pyinstaller LogicBouncer.spec --clean --noconfirm

echo "=== Step 3b: Fix Python symlinks and framework copies ==="
APP="dist/$APP_NAME.app"

PYTHON_SRC="$APP/Contents/Frameworks/Python.framework/Versions/3.12/Python"

if [ ! -f "$PYTHON_SRC" ]; then
    echo "ERROR: Python binary not found at $PYTHON_SRC"
    exit 1
fi

echo "  Python binary found at: $PYTHON_SRC"

# Copy the real binary to both expected locations BEFORE deleting the framework
cp "$PYTHON_SRC" "$APP/Contents/Frameworks/Python_real"
echo "  Saved real Python binary"

# Remove duplicate Python.framework copies
rm -rf "$APP/Contents/Frameworks/Python.framework"
rm -rf "$APP/Contents/Resources/Python.framework"
echo "  Removed Python.framework duplicates"

# Remove any existing symlinks and put real copies in place
rm -f "$APP/Contents/Frameworks/Python"
rm -f "$APP/Contents/Resources/Python"

cp "$APP/Contents/Frameworks/Python_real" "$APP/Contents/Frameworks/Python"
cp "$APP/Contents/Frameworks/Python_real" "$APP/Contents/Resources/Python"
rm "$APP/Contents/Frameworks/Python_real"

echo "  Created real Python binaries in Frameworks and Resources"

echo "=== Step 4: Sign app bundle ==="

sign() {
    codesign --force --sign "$SIGN_ID" \
        --options runtime \
        --timestamp \
        --entitlements entitlements.plist \
        "$1"
}

# Sign all .so and .dylib files inside-out
find "$APP/Contents/Frameworks" -name "*.so" -o -name "*.dylib" | while read f; do sign "$f"; done
find "$APP/Contents/Resources" -name "*.so" -o -name "*.dylib" | while read f; do sign "$f"; done

# Sign loose Python binaries if present
[ -f "$APP/Contents/Resources/Python" ] && sign "$APP/Contents/Resources/Python"
[ -f "$APP/Contents/Frameworks/Python" ] && sign "$APP/Contents/Frameworks/Python"

# Sign main executable
sign "$APP/Contents/MacOS/$APP_NAME"

# Sign the app bundle last
sign "$APP"

echo "=== Step 5: Verify signature ==="
codesign --verify --deep --strict "dist/$APP_NAME.app"
spctl --assess --type exec "dist/$APP_NAME.app" 2>/dev/null || \
    echo "  (spctl assess may fail before notarization — that's expected)"

echo "=== Step 6: Create DMG ==="
STAGING="/tmp/${APP_NAME}_dmg_staging"
rm -rf "$STAGING"
mkdir "$STAGING"

# Use ditto instead of cp -r to preserve code signatures and extended attributes
ditto "dist/$APP_NAME.app" "$STAGING/$APP_NAME.app"
ln -s /Applications "$STAGING/Applications"

hdiutil create \
    -volname "Logic Bouncer" \
    -srcfolder "$STAGING" \
    -ov -format UDZO \
    "/tmp/$DMG_NAME.dmg"

rm -rf "$STAGING"

codesign --sign "$SIGN_ID" --timestamp "/tmp/$DMG_NAME.dmg"

echo "=== Step 7: Notarize DMG ==="
xcrun notarytool submit "/tmp/$DMG_NAME.dmg" \
    --keychain-profile "$NOTARY_PROFILE" \
    --wait --timeout 15m

echo "=== Step 8: Staple ==="
xcrun stapler staple "/tmp/$DMG_NAME.dmg"
xcrun stapler staple "dist/$APP_NAME.app"

echo "=== Step 9: Copy DMG to Desktop ==="
cp "/tmp/$DMG_NAME.dmg" "$HOME/Desktop/$DMG_NAME.dmg"

echo ""
echo "================================================"
echo "✓ Done! DMG at ~/Desktop/$DMG_NAME.dmg"
echo "================================================"
