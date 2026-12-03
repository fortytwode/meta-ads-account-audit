"""Find and write audit artifacts without mixing labels or dates."""
import os
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile


def validate_label(label: str) -> None:
    if (
        not label.strip()
        or label in {".", ".."}
        or any(char in '/\\:' or ord(char) < 32 or ord(char) == 127 for char in label)
    ):
        raise ValueError("Audit label must be a non-empty filename label, without path separators.")


def latest_artifact(
    directory: Path, prefix: str, label: str, suffix: str
) -> tuple[Path, str] | None:
    validate_label(label)
    name_prefix = f"{prefix}_{label}_"
    candidates = []
    if not directory.is_dir():
        return None
    for path in directory.iterdir():
        if not path.name.startswith(name_prefix) or not path.name.endswith(suffix):
            continue
        stamp = path.name[len(name_prefix):-len(suffix)]
        try:
            if date.fromisoformat(stamp).isoformat() != stamp:
                continue
        except ValueError:
            continue
        if not path.is_symlink() and path.is_file():
            candidates.append((stamp, path))
    if not candidates:
        return None
    stamp, path = max(candidates)
    return path, stamp


@contextmanager
def atomic_artifact_writer(path: Path):
    # A unique temp file prevents same-date runs from writing through each
    # other's file handles. The last completed replacement wins.
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
        ) as stream:
            temporary_path = Path(stream.name)
            yield stream
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
