#!/usr/bin/env sh
# One-liner installer: curl -fsSL https://raw.githubusercontent.com/ORG/REPO/main/install.sh | sh
# Override: PBG_VERSION=v1.0.0 PBG_REPO=FasterApiWeb/prompt-budget-guard

set -eu

PBG_REPO="${PBG_REPO:-FasterApiWeb/prompt-budget-guard}"
PBG_VERSION="${PBG_VERSION:-latest}"

die() {
  echo "install.sh: $*" >&2
  exit 1
}

detect_os() {
  uname_s=$(uname -s 2>/dev/null || echo unknown)
  uname_m=$(uname -m 2>/dev/null || echo unknown)
  case "$uname_s" in
    Linux)
      case "$uname_m" in
        x86_64) echo linux-amd64 ;;
        aarch64) die "Linux aarch64 binary not published; use pip or build from source" ;;
        *) die "unsupported Linux arch: $uname_m" ;;
      esac
      ;;
    Darwin)
      case "$uname_m" in
        arm64) echo macos-arm64 ;;
        x86_64) die "macOS x86_64 binary not published; use arm64 or pip" ;;
        *) die "unsupported Darwin arch: $uname_m" ;;
      esac
      ;;
    MINGW*|MSYS*|CYGWIN*)
      echo windows-amd64
      ;;
    *)
      die "unsupported OS: $uname_s"
      ;;
  esac
}

OS_KEY=$(detect_os)
if [ "$OS_KEY" = "windows-amd64" ]; then
  ASSET="pbg-windows-amd64.exe"
  OUT="${PBG_INSTALL_DIR:-$HOME/bin}/pbg.exe"
else
  ASSET="pbg-${OS_KEY}"
  OUT="${PBG_INSTALL_DIR:-$HOME/.local/bin}/pbg"
fi

if [ "$PBG_VERSION" = "latest" ]; then
  URL="https://github.com/${PBG_REPO}/releases/latest/download/${ASSET}"
else
  URL="https://github.com/${PBG_REPO}/releases/download/${PBG_VERSION}/${ASSET}"
fi

TMP="${TMPDIR:-/tmp}/pbg-install-$$"
mkdir -p "$TMP"
trap 'rm -rf "$TMP"' EXIT INT TERM

echo "Downloading ${URL} ..."
curl -fsSL "$URL" -o "$TMP/$ASSET"

mkdir -p "$(dirname "$OUT")"
cp "$TMP/$ASSET" "$OUT"
if [ "$OS_KEY" != "windows-amd64" ]; then
  chmod +x "$OUT"
fi

echo "Installed to $OUT"
echo "Verify: $OUT version"
