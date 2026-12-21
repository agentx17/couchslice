#!/bin/bash
# Builds the unsigned iPhone app on the Mac: ~/phone-print-build/PhonePrint.ipa
# Everything (Flutter, pub cache, CocoaPods gems and caches, Xcode derived data) stays in ~/phone-print-build.
# Layout expected there: flutter/ (Flutter SDK), gems/ (CocoaPods), src/app/ (copy of the repo's app/).
# Run on the Mac:  bash ~/phone-print-build/build_ios.sh
# Sign it on the phone with Feather (no Apple signing is done here).
#
# One-time setup (macOS system Ruby 2.6, so CocoaPods dependencies are pinned):
#   Flutter 3.50.3 arm64 zip from storage.googleapis.com/flutter_infra_release (check SHA-256
#   against releases_macos.json), unzip into ~/phone-print-build/flutter.
#   GEM_HOME=~/phone-print-build/gems GEM_PATH=$GEM_HOME gem install --no-document --conservative
#     ffi:1.16.3 minitest:5.15.0 zeitwerk:2.6.18 json:2.7.6 rexml:3.3.9 CFPropertyList:3.0.7
#     nkf:0.2.0 xcodeproj:1.25.1 nap:1.1.1 concurrent-ruby:1.3.4 i18n:1.14.6 tzinfo:2.0.6
#     activesupport:6.1.7.10 cocoapods:1.15.2   (one `gem install NAME -v VER` each, in that order)
#   then `gem uninstall concurrent-ruby` any version other than 1.3.4 (newer ones break activesupport 6.1).
# CocoaPods is needed only because flutter_inappwebview_ios has no Swift Package Manager support.
set -euo pipefail
B="$HOME/phone-print-build"
MIN_FREE_GB=3

free_gb() { df -g "$B" | awk 'NR==2 {print $4}'; }
check_space() {
  local f; f=$(free_gb)
  echo "free space: ${f} GB ($1)"
  if [ "$f" -lt "$MIN_FREE_GB" ]; then echo "STOP: under ${MIN_FREE_GB} GB free"; exit 2; fi
}

# Xcode ignores HOME and writes ~/Library/Developer/Xcode/DerivedData/{Runner,Pods}-*; remove the ones this run creates.
DD="$HOME/Library/Developer/Xcode/DerivedData"
DD_BEFORE=$(ls -A "$DD" 2>/dev/null || true)
cleanup_dd() {
  for d in "$DD"/Runner-* "$DD"/Pods-*; do
    [ -d "$d" ] || continue
    if ! grep -qxF "$(basename "$d")" <<<"$DD_BEFORE"; then rm -rf "$d"; echo "removed derived data $(basename "$d")"; fi
  done
}
trap cleanup_dd EXIT

# Keep Flutter/Dart/CocoaPods user files out of the real home folder.
export HOME="$B/home"
export PUB_CACHE="$B/pub-cache"
export GEM_HOME="$B/gems" GEM_PATH="$B/gems"
export CP_HOME_DIR="$B/home/.cocoapods"
export FLUTTER_SUPPRESS_ANALYTICS=true DART_SUPPRESS_ANALYTICS=true
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8   # CocoaPods needs UTF-8
export PATH="$B/flutter/bin:$B/gems/bin:/usr/bin:/bin:/usr/sbin:/sbin"
mkdir -p "$HOME" "$PUB_CACHE"

check_space "start"
flutter --disable-analytics >/dev/null 2>&1 || true
cd "$B/src/app"
flutter pub get
check_space "after pub get"
flutter build ios --release --no-codesign
check_space "after build"

APP="$B/src/app/build/ios/iphoneos/Runner.app"
test -d "$APP"
rm -rf "$B/ipa" "$B/PhonePrint.ipa" && mkdir -p "$B/ipa/Payload"
cp -R "$APP" "$B/ipa/Payload/"
(cd "$B/ipa" && /usr/bin/zip -qry "$B/PhonePrint.ipa" Payload)
rm -rf "$B/ipa"
ls -l "$B/PhonePrint.ipa"
shasum -a 256 "$B/PhonePrint.ipa"
