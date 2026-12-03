"""End-to-end RC smoke test invoking scripts/smoke_rc.py."""

from __future__ import annotations

import sys
from pathlib import Path


def test_rc_smoke_script() -> None:
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from scripts.smoke_rc import run_local_smoke

    res = run_local_smoke()
    assert res == {"smoke_passed": True}
