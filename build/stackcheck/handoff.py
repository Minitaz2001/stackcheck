"""Which rules/schema directory to run against: $STACKCHECK_HANDOFF, else handoff/v0.1 (the frozen baseline)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / "handoff" / "v0.1"


def handoff_dir() -> Path:
    p = os.environ.get("STACKCHECK_HANDOFF")
    return (Path(p) if Path(p).is_absolute() else ROOT / p) if p else DEFAULT
