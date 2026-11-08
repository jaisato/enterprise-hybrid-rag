"""Authenticate a bundle against an independently retained manifest before parsing its SQL."""

import hashlib
import json
import re
import sys
from pathlib import Path

NAMES = {"database.dump.age", "checkpoint.json", "images.txt"}


def verify_backup(bundle: Path, checkpoint: Path) -> None:
    root, checkpoint = bundle.resolve(), checkpoint.resolve()
    trusted_manifest = Path(str(checkpoint) + ".manifest.json").resolve()
    for path in (checkpoint, trusted_manifest):
        if path.is_relative_to(root) or path.stat().st_mode & 0o022:
            raise ValueError(
                "Trust files must be outside the bundle and not writable by other users"
            )
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest != json.loads(trusted_manifest.read_text()):
        raise ValueError("Trusted backup manifest mismatch")
    if set(manifest) != {"format", "sha256"} or manifest["format"] != 1:
        raise ValueError("Unsupported backup manifest")
    if set(manifest["sha256"]) != NAMES:
        raise ValueError("Unexpected backup files")
    for name, expected in manifest["sha256"].items():
        path = root / name
        if path.is_symlink() or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError("Invalid backup entry")
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise ValueError("Backup checksum mismatch")
    if json.loads(checkpoint.read_text()) != json.loads((root / "checkpoint.json").read_text()):
        raise ValueError("Trusted checkpoint mismatch")


if __name__ == "__main__":
    try:
        verify_backup(Path(sys.argv[1]), Path(sys.argv[2]))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        message = (
            str(error) if type(error) is ValueError else "Invalid or unavailable backup trust files"
        )
        raise SystemExit(message) from None
