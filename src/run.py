#!/usr/bin/env python3
"""
run.py — Launcher for Aereo Battery Fleet Manager.

Sets up the environment and launches the PyQt6 desktop application.

Usage:
    python run.py

Requirements:
    pip install PyQt6 pandas numpy scipy msal requests
"""

import sys
import os
from pathlib import Path

# Ensure src/ is on the path
src_dir = Path(__file__).parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))


def check_dependencies():
    """Verify required packages are installed."""
    missing = []
    for pkg in ["PyQt6", "pandas", "numpy", "scipy"]:
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg)

    if missing:
        print(f"Missing required packages: {', '.join(missing)}")
        print(f"Install with: pip install {' '.join(missing)}")
        sys.exit(1)


def main():
    check_dependencies()

    # Import and run the app
    from main_app import main as app_main
    app_main()


if __name__ == "__main__":
    main()
