"""Stored uploads: one DuckDB file per dataset, with a JSON sidecar holding its name and profile.

Uploaded tables are never written to after loading, so the profile saved at upload stays true.
A database without a readable sidecar is not a dataset.
"""

import csv
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.db.database import (
    DatasetExistsError,
    InvalidUploadError,
    dataset_path,
    db_session,
    get_uploads_dir,
    list_datasets,
    load_csv,
)
from app.routers import datasets_limits
from app.services import upload_queries
from app.services.profiler import TableProfile, looks_headerless, profile_columns
from app.services.sql_worker import demo_mode

LOG = logging.getLogger("statlens.uploads")
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_COLUMNS = 500  # every column costs a query and a card
MAX_NAME = 200
CHUNK = 1024 * 1024
_ID_RE = re.compile(r"upload_[0-9a-f]{6}")
_LOCK = threading.Lock()  # one upload loads at a time, so two can never claim one id


class UploadRejected(Exception):
    """The upload cannot be accepted (API error code `upload_invalid`)."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def max_upload_bytes() -> int:
    """`MAX_UPLOAD_BYTES`, unless the environment (or demo mode) sets another cap."""
    return datasets_limits.max_upload_bytes(MAX_UPLOAD_BYTES)


def too_large() -> UploadRejected:
    message = f"The file is larger than {max_upload_bytes() / 1024 / 1024:g} MB."
    if demo_mode():
        message += " That is the public demo's limit; run StatLens locally for larger files."
    return UploadRejected(message, 413)


@dataclass(frozen=True)
class Upload:
    id: str
    name: str
    profile: TableProfile


def _sidecar(dataset: str) -> Path:
    return get_uploads_dir() / f"{dataset}.json"


def _partial(dataset: str) -> Path:
    return _sidecar(dataset).with_suffix(".json.tmp")


def find(dataset: str) -> Upload | None:
    """The stored upload with this id, or None."""
    if not _ID_RE.fullmatch(dataset) or not dataset_path(dataset).is_file():
        return None
    try:
        data = json.loads(_sidecar(dataset).read_text(encoding="utf-8"))
        return Upload(dataset, str(data["name"]), TableProfile.from_dict(data["profile"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def list_uploads() -> list[Upload]:
    """Every stored upload, oldest first."""
    found = []
    for dataset in list_datasets():
        if upload := find(dataset):
            try:
                found.append((_sidecar(dataset).stat().st_mtime, dataset, upload))
            except FileNotFoundError:  # evicted since `find`
                continue
    return [upload for _, _, upload in sorted(found, key=lambda f: f[:2])]


def file_name(raw: str | None) -> str:
    """The client's file name without any directory or control characters."""
    base = re.split(r"[/\\]", raw or "")[-1]
    base = "".join(c for c in base if c.isprintable()).strip()
    return base[:MAX_NAME] or "upload.csv"


def table_name(name: str) -> str:
    """The file stem as a table name (Wave 3 pin 1)."""
    table = re.sub(r"[^a-z0-9_]", "_", Path(name).stem.lower()) or "upload"
    if table[0].isdigit():
        table = f"t_{table}"
    return table[:64]


def _spool(source: BinaryIO, target: BinaryIO) -> str:
    """Copy the upload to `target`, enforcing the size cap; returns the content's SHA-256."""
    digest, size, limit = hashlib.sha256(), 0, max_upload_bytes()
    while chunk := source.read(CHUNK):
        size += len(chunk)
        if size > limit:
            raise too_large()
        digest.update(chunk)
        target.write(chunk)
    return digest.hexdigest()


def _load(path: Path, table: str, seed: str) -> str:
    """Load the CSV into a new dataset. Ids come from the content, so no randomness is needed;
    a taken id (the same file again, or a hash collision) moves on to the next candidate.
    """
    for attempt in range(1000):
        dataset = "upload_" + hashlib.sha256(f"{seed}:{attempt}".encode()).hexdigest()[:6]
        try:
            load_csv(path, table, dataset=dataset)
        except DatasetExistsError:
            continue
        return dataset
    raise UploadRejected("This file has been uploaded too many times.")


def _unsplit(names: list[str], source: Path) -> bool:
    """One column whose header line holds several fields: the loader gave up on splitting.

    This is what a file with ragged rows turns into. A header that is a single quoted field, such
    as `"price, usd"`, belongs to a real one-column file.
    """
    if len(names) != 1:
        return False
    for delimiter in (d for d in ",;\t|" if d in names[0]):
        with source.open(encoding="utf-8-sig", newline="") as handle:
            rows = csv.reader(handle, delimiter=delimiter, skipinitialspace=True)
            try:
                header = next((row for row in rows if any(cell.strip() for cell in row)), [])
            except csv.Error:  # a field too long to be a column name
                return True
        if len(header) > 1:
            return True
    return False


def _profile(dataset: str, table: str, source: Path) -> TableProfile:
    with db_session(dataset) as conn:
        dtypes = upload_queries.get_column_types(conn, table)
        if len(dtypes) > MAX_COLUMNS:
            raise UploadRejected(f"The file has more than {MAX_COLUMNS} columns.")
        if _unsplit(list(dtypes), source):
            raise UploadRejected(
                "The rows do not all have the same fields as the header, so no columns could be "
                "told apart."
            )
        if looks_headerless(list(dtypes)):
            raise UploadRejected(
                "The first row looks like data, not column names. Add a header row."
            )
        frame = upload_queries.get_profile_frame(conn, table, dtypes)
    return TableProfile(table, len(frame), tuple(profile_columns(frame, dtypes)))


def _remove(dataset: str) -> None:
    for path in (_sidecar(dataset), _partial(dataset), dataset_path(dataset)):
        path.unlink(missing_ok=True)


def _evict(keep: str) -> None:
    """Drop the oldest uploads beyond the configured number (none by default), never `keep`."""
    limit = datasets_limits.max_uploads()
    if limit is None:
        return
    others = [upload.id for upload in list_uploads() if upload.id != keep]
    for dataset in others[: max(len(others) + 1 - limit, 0)]:
        try:
            _remove(dataset)
        except OSError:  # a file still open (Windows): the sidecar is gone, so it is unlisted
            LOG.warning("could not remove all files of evicted upload %s", dataset)


def create(source: BinaryIO, raw_name: str | None) -> Upload:
    """Store, load and profile an uploaded CSV. A rejected file leaves nothing behind."""
    name = file_name(raw_name)
    table = table_name(name)
    handle, temp = tempfile.mkstemp(prefix="statlens_upload_", suffix=".csv")
    temp_path = Path(temp)
    try:
        with os.fdopen(handle, "wb") as target:
            content = _spool(source, target)
        with _LOCK:
            try:
                dataset = _load(temp_path, table, f"{name}:{content}")
            except InvalidUploadError as error:
                message = str(error)
                if message.startswith("Failed to parse"):  # DuckDB's text holds server paths
                    message = (
                        "The file could not be parsed as CSV. Check the quoting, and that every "
                        "row has the same fields as the header."
                    )
                raise UploadRejected(message) from error
            try:
                upload = Upload(dataset, name, _profile(dataset, table, temp_path))
                record = {"name": name, "profile": upload.profile.to_dict()}
                partial = _partial(dataset)
                partial.write_text(json.dumps(record), encoding="utf-8")
                os.replace(partial, _sidecar(dataset))
            except BaseException:
                _remove(dataset)
                raise
            _evict(keep=upload.id)
        return upload
    finally:
        temp_path.unlink(missing_ok=True)
