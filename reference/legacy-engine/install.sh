#!/bin/bash
set -e
echo "Installing NC Pro-Se Litigation Engine..."
pip install -r requirements.txt
playwright install chromium
git config core.hooksPath scripts
echo ""
echo "Installation complete. Run ./run.sh to start."
