#!/bin/bash
# Linux/macOS build: dist/ThzLab (and ThzLab.app on macOS)
set -e
app_name="${1:-ThzLab}"
uv sync --locked
# mermaid.js for the viewer's diagrams (kept once fetched)
uv run python scripts/fetch_web_assets.py
# ThzLab (the window) and thzlab-cli in one folder
uv run pyinstaller ThzLab.spec -y -- --folder "$app_name"
