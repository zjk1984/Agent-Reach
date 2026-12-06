#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Same tri-model backtest with inference_sample_count=10 (small only path)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_OUT = _ROOT.parent / "reports" / "tri_model_backtest_sample10.json"

cmd = [
    sys.executable,
    str(_ROOT / "run_portfolio_tri_model_backtest.py"),
    "--folds",
    "6",
    "--holdout-days",
    "5",
    "--sample-count",
    "10",
    "-o",
    str(_OUT),
]
raise SystemExit(subprocess.call(cmd))