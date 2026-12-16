#!/usr/bin/env python3
"""Start Deskmate: python run.py  (options: --port 8765 --no-browser)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deskmate.app import main  # noqa: E402

if __name__ == "__main__":
    main()
