#!/usr/bin/env bash
# One-time setup: creates a virtual environment and installs all dependencies.
# Usage: bash setup.sh
set -e

echo "Creating virtual environment (venv)..."
python3 -m venv venv

echo "Activating virtual environment..."
source venv/bin/activate

echo "Installing dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

if [ ! -f .env ]; then
    echo "Creating .env from .env.example (edit this with your Reddit API credentials)..."
    cp .env.example .env
fi

echo ""
echo "Setup complete."
echo "Next steps:"
echo "  1. Edit .env with your Reddit API credentials"
echo "  2. Edit config.yaml with your recurring posts"
echo "  3. Activate the venv in future sessions with: source venv/bin/activate"
echo "  4. Run:  python reddit_poster.py --list"
