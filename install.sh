#!/usr/bin/env bash
set -e

echo "========================================="
echo "  subalign Installation Wizard"
echo "========================================="

# 1. Check FFmpeg
if ! command -v ffmpeg &> /dev/null; then
    echo "⚠️  WARNING: 'ffmpeg' was not found on your system!"
    echo "   ffmpeg is required for subalign to perform audio analysis."
    echo "   Ubuntu/Debian: sudo apt install ffmpeg"
    echo "   Fedora/RHEL:   sudo dnf install ffmpeg"
    echo "   Arch Linux:    sudo pacman -S ffmpeg"
    echo "   macOS:         brew install ffmpeg"
    echo ""
fi

# 2. Check Python
if ! command -v python3 &> /dev/null; then
    echo "❌ ERROR: Python 3 was not found. Please install Python 3.9 or higher."
    exit 1
fi

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$PROJECT_DIR/.venv"

echo "📦 1/3: Creating virtual environment (.venv)..."
python3 -m venv "$VENV_DIR"

echo "⬇️  2/3: Installing dependencies..."
"$VENV_DIR/bin/pip" install --upgrade pip --quiet
"$VENV_DIR/bin/pip" install -e "$PROJECT_DIR" --quiet

echo "🔗 3/3: Creating CLI symlink..."
mkdir -p "$HOME/.local/bin"
ln -sf "$VENV_DIR/bin/subalign" "$HOME/.local/bin/subalign"

echo ""
echo "========================================="
echo "🎉 Installation Completed Successfully!"
echo "========================================="
echo ""
echo "You can now open a terminal in any directory and run:"
echo ""
echo "  • Sync all episodes in current folder: subalign batch"
echo "  • Sync a single movie:                 subalign sync movie.mkv subtitles.srt"
echo "  • Show help menu:                      subalign --help"
echo ""
if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then
    echo "⚠️  Note: If ~/.local/bin is not in your PATH,"
    echo "   add the following line to your shell profile (~/.bashrc or ~/.zshrc):"
    echo '   export PATH="$HOME/.local/bin:$PATH"'
fi
