#!/bin/bash
# install-skill.sh — Install the prompt-budget-guard Claude Code skill
# Usage:
#   bash install-skill.sh              # global install → ~/.claude/skills/
#   bash install-skill.sh --project    # project install → ./.claude/skills/

set -euo pipefail

SKILL_NAME="prompt-budget-guard"
GITHUB_REPO="fasterapiweb/prompt-budget-guard"
ZIP_NAME="prompt-budget-guard.zip"
RELEASE_URL="https://github.com/${GITHUB_REPO}/releases/latest/download/${ZIP_NAME}"

# ── terminal colours ──────────────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
NC='\033[0m'

info()  { echo -e "${BOLD}[pbg-install]${NC} $*"; }
ok()    { echo -e "${GREEN}[pbg-install]${NC} $*"; }
warn()  { echo -e "${YELLOW}[pbg-install]${NC} $*" >&2; }
die()   { echo -e "${RED}[pbg-install] ERROR:${NC} $*" >&2; exit 1; }

# ── parse arguments ───────────────────────────────────────────────────────────
PROJECT_INSTALL=false
for arg in "$@"; do
  case "$arg" in
    --project) PROJECT_INSTALL=true ;;
    --help|-h)
      echo "Usage: bash install-skill.sh [--project]"
      echo ""
      echo "Options:"
      echo "  --project   Install to .claude/skills/ in the current directory"
      echo "              instead of the global ~/.claude/skills/ directory."
      exit 0
      ;;
    *) die "Unknown option: $arg  (use --help for usage)" ;;
  esac
done

# ── resolve install directory ─────────────────────────────────────────────────
if $PROJECT_INSTALL; then
  INSTALL_BASE="$(pwd)/.claude/skills"
  info "Project install: ${INSTALL_BASE}/${SKILL_NAME}"
else
  INSTALL_BASE="${HOME}/.claude/skills"
  info "Global install: ${INSTALL_BASE}/${SKILL_NAME}"
fi
INSTALL_DIR="${INSTALL_BASE}/${SKILL_NAME}"

# ── 1. check Claude Code is installed ────────────────────────────────────────
info "Checking for Claude Code..."
if ! command -v claude &>/dev/null; then
  die "Claude Code is not installed or not in PATH.\n       Install it from: https://claude.ai/code"
fi
CLAUDE_VERSION=$(claude --version 2>&1 | head -1 || echo "unknown")
ok "Claude Code detected: ${CLAUDE_VERSION}"

# ── 2. create skills directory ────────────────────────────────────────────────
info "Creating ${INSTALL_BASE} (if not exists)..."
mkdir -p "${INSTALL_BASE}"

# ── 3. download latest release ZIP ───────────────────────────────────────────
info "Downloading latest release from GitHub..."
TMP_DIR=$(mktemp -d)
trap 'rm -rf "${TMP_DIR}"' EXIT

if command -v curl &>/dev/null; then
  curl -fsSL "${RELEASE_URL}" -o "${TMP_DIR}/${ZIP_NAME}" \
    || die "Download failed. Check your internet connection and that a release exists at:\n       ${RELEASE_URL}"
elif command -v wget &>/dev/null; then
  wget -q "${RELEASE_URL}" -O "${TMP_DIR}/${ZIP_NAME}" \
    || die "Download failed. Check your internet connection and that a release exists at:\n       ${RELEASE_URL}"
else
  die "Neither 'curl' nor 'wget' found. Install one and retry."
fi
ok "Download complete."

# ── 4. validate and extract ───────────────────────────────────────────────────
info "Validating archive..."
unzip -t "${TMP_DIR}/${ZIP_NAME}" >/dev/null \
  || die "Archive validation failed — the downloaded ZIP may be corrupt."

info "Extracting..."
unzip -q "${TMP_DIR}/${ZIP_NAME}" -d "${TMP_DIR}/extracted"

# The ZIP contains skills/prompt-budget-guard/ — locate the skill root
SKILL_SRC=$(find "${TMP_DIR}/extracted" -maxdepth 2 -name "SKILL.md" -print -quit 2>/dev/null | xargs dirname 2>/dev/null || true)
if [[ -z "${SKILL_SRC}" ]]; then
  die "Could not locate SKILL.md in the downloaded archive."
fi

# ── 5. copy to install directory ──────────────────────────────────────────────
info "Installing to ${INSTALL_DIR}..."
rm -rf "${INSTALL_DIR}"
cp -r "${SKILL_SRC}" "${INSTALL_DIR}"

# ── 6. verify install ─────────────────────────────────────────────────────────
if [[ ! -f "${INSTALL_DIR}/SKILL.md" ]]; then
  die "Installation check failed — SKILL.md not found at ${INSTALL_DIR}/SKILL.md"
fi
ok "Verification passed: SKILL.md present."

# ── done ──────────────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}${BOLD}prompt-budget-guard skill installed.${NC}"
echo "Restart Claude Code and type /pbg to verify."
echo ""
if $PROJECT_INSTALL; then
  warn "Project install: commit .claude/ to version-control to share with your team."
fi
