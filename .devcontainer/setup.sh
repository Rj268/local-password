#!/usr/bin/env bash
# Installs what the Linux CI job installs, plus the lint and coverage tools.
set -euo pipefail
sudo apt-get update
sudo apt-get install -y python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-cryptography \
  python3-pyperclip python3-yaml python3-venv xclip xvfb
python3 -m venv --system-site-packages "$HOME/.venvs/local-password"
"$HOME/.venvs/local-password/bin/pip" install --quiet coverage ruff==0.16.9 mypy==2.3.1
echo "source \$HOME/.venvs/local-password/bin/activate" >> "$HOME/.bashrc"
echo "Ready. Run the desktop tests with: xvfb-run -a python -m unittest discover -s tests -t ."
