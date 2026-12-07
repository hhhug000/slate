#!/usr/bin/env python3
"""Run Slate straight from the source tree without installing it."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from slate.app import main  # noqa: E402

sys.exit(main())
