@echo off
chcp 65001 >nul
cd /d "%~dp0"
uv run --no-project --with-requirements requirements.txt python crawl_591.py --loop %*
pause
