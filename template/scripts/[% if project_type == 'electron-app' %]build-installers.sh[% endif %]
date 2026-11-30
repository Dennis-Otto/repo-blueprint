#!/usr/bin/env bash
# Builds the installers of the app for the system that runs it, as the release does on
# Windows, macOS and Linux, and copies them into a folder:
#   bash scripts/build-installers.sh [folder] [version]
# The folder is release/installers by default, the version that of package.json; a
# beta, such as 1.3.0-beta.2, is built with its own version. The installers are
# unsigned unless electron-builder finds the secrets of a signature in the environment.
#
# The blueprint keeps this file current: https://github.com/Dennis-Otto/repo-blueprint
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

out="${1:-release/installers}"
version="${2:-$(node -p 'require("./package.json").version')}"
if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]]; then
  echo "The version $version is not one of SemVer, such as 1.3.0 or 1.3.0-beta.2." >&2
  exit 1
fi

signed=()
case "$(uname -s)" in
  MINGW* | MSYS* | CYGWIN* | Windows_NT) targets=(--win nsis --x64) ;;
  Darwin)
    targets=(--mac dmg zip --x64 --arm64)
    # Apple silicon runs no code without a valid signature, and electron-builder
    # signs nothing without a certificate: the app is signed ad hoc then, without the
    # hardened runtime, whose library validation an ad-hoc signature can't pass. In a
    # pull request electron-builder signs nothing unless told to, which holds no
    # secret here, as an ad-hoc signature needs none.
    if [[ -z "${CSC_LINK:-}" ]]; then
      signed=(--config.mac.identity=- --config.mac.hardenedRuntime=false)
      export CSC_FOR_PULL_REQUEST=true
    fi
    ;;
  Linux) targets=(--linux AppImage --x64) ;;
  *)
    echo "electron-builder builds no installer on $(uname -s)." >&2
    exit 1
    ;;
esac

npm run --silent build
rm -rf release
# Without the secrets of a signature, electron-builder looks for no certificate in the
# keychain of the system, so a build on a Mac of a developer is signed ad hoc as well.
if [[ -z "${CSC_LINK:-}" ]]; then
  export CSC_IDENTITY_AUTO_DISCOVERY=false
fi
# ${signed[@]+...}: the Bash 3.2 of macOS takes an empty array under set -u only so.
npx --no -- electron-builder "${targets[@]}" ${signed[@]+"${signed[@]}"} --publish never \
  --config.extraMetadata.version="$version"

mkdir -p "$out"
shopt -s nullglob
installers=(release/*.exe release/*.dmg release/*.zip release/*.AppImage release/*.blockmap release/latest*.yml)
if ((${#installers[@]} == 0)); then
  echo "electron-builder wrote no installer into release/." >&2
  exit 1
fi
for installer in "${installers[@]}"; do
  name="${installer##*/}"
  if [[ ! "$name" =~ ^[A-Za-z0-9]([A-Za-z0-9._+-]*[A-Za-z0-9])?$ ]]; then
    echo "GitHub would rename the installer $name; artifactName of electron-builder.yml names it with letters, digits, '.', '_', '+' and '-' only." >&2
    exit 1
  fi
  cp "$installer" "$out/$name"
  echo "$out/$name"
done
