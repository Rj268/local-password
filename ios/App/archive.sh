#!/usr/bin/env bash
# Archive the iPhone app without any Apple certificate:
#   bash ios/App/archive.sh <output.xcarchive> <build number>
# The archive is signed ad hoc ("-"), which needs no key and keeps the entitlements. Exporting it
# (.github/workflows/ios-testflight.yml) signs it again with Apple's cloud-managed distribution
# certificate. Letting Xcode sign the archive itself makes a new Apple Development certificate on
# every fresh build machine, until the account reaches its limit and every build fails.
set -euo pipefail

archive=${1:?output .xcarchive}
build_number=${2:?build number}
root=$(cd "$(dirname "$0")/../.." && pwd)
team=$(tr -d '[:space:]' < "$root/packaging/macos/apple-team-id.txt")

xcodebuild archive -project "$root/ios/App/LocalPassword.xcodeproj" -scheme LocalPassword \
  -configuration Release -destination 'generic/platform=iOS' -archivePath "$archive" \
  CODE_SIGN_STYLE=Automatic CODE_SIGN_IDENTITY=- AD_HOC_CODE_SIGNING_ALLOWED=YES \
  DEVELOPMENT_TEAM="$team" CURRENT_PROJECT_VERSION="$build_number"
python3 "$root/tools/check_ios_signature.py" "$archive"
