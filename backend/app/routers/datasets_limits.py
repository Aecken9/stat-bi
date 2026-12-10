"""Upload limits from the environment, read on every use. Nothing changes when they are unset.

`STATLENS_MAX_UPLOAD_MB` caps one CSV (demo default 5) and `STATLENS_MAX_UPLOADS` caps how many
uploaded datasets are kept, oldest evicted first (demo default 20; unlimited otherwise).
"""

import os

from app.services.sql_worker import demo_mode

DEMO_MAX_UPLOAD_MB = 5
DEMO_MAX_UPLOADS = 20


def _positive(name: str) -> int | None:
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return None
    return value if value > 0 else None


def max_upload_bytes(default: int) -> int:
    """The size cap for one upload, in bytes."""
    mb = _positive("STATLENS_MAX_UPLOAD_MB") or (DEMO_MAX_UPLOAD_MB if demo_mode() else None)
    return default if mb is None else mb * 1024 * 1024


def max_uploads() -> int | None:
    """How many uploaded datasets are kept; None for no limit."""
    return _positive("STATLENS_MAX_UPLOADS") or (DEMO_MAX_UPLOADS if demo_mode() else None)
