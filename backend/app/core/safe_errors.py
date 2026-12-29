"""Describe an error in a log line without its message, which can hold addresses or names."""

from pathlib import Path
import traceback

_APP_ROOT = str(Path(__file__).resolve().parents[1])


def safe_error(exc: BaseException) -> str:
    """The error type and the application line that raised it, such as "KeyError at school_emails.py:210"."""
    frames = reversed(traceback.extract_tb(exc.__traceback__))
    frame = next((f for f in frames if f.filename.startswith(_APP_ROOT)), None)
    return f"{type(exc).__name__} at {Path(frame.filename).name}:{frame.lineno}" if frame else type(exc).__name__
