#!/usr/bin/env python3
"""Shim: the shared renderer lives at collectors/render_report.py. Same CLI: <outdir> <engine> [collector_version]."""
import os
import runpy
import sys

sys.argv[0] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "render_report.py")
runpy.run_path(sys.argv[0], run_name="__main__")
