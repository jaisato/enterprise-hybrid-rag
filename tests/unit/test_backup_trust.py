import hashlib
import json
from pathlib import Path

import pytest

from scripts.verify_backup import NAMES, verify_backup


def bundle_fixture(root: Path) -> tuple[Path, Path]:
    bundle = root / "bundle"
    bundle.mkdir()
    for name in NAMES:
        (bundle / name).write_bytes(b"{}" if name == "checkpoint.json" else b"original")
    manifest = {
        "format": 1,
        "sha256": {
            name: hashlib.sha256((bundle / name).read_bytes()).hexdigest() for name in NAMES
        },
    }
    (bundle / "manifest.json").write_text(json.dumps(manifest))
    checkpoint = root / "trusted.json"
    checkpoint.write_text("{}")
    Path(str(checkpoint) + ".manifest.json").write_text(json.dumps(manifest))
    return bundle, checkpoint


def test_independent_manifest_detects_forged_bundle_and_hashes(tmp_path: Path) -> None:
    bundle, checkpoint = bundle_fixture(tmp_path)
    verify_backup(bundle, checkpoint)
    (bundle / "database.dump.age").write_bytes(b"replacement encrypted SQL")
    manifest = json.loads((bundle / "manifest.json").read_text())
    manifest["sha256"]["database.dump.age"] = hashlib.sha256(
        (bundle / "database.dump.age").read_bytes()
    ).hexdigest()
    (bundle / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Trusted backup manifest mismatch"):
        verify_backup(bundle, checkpoint)


def test_corruption_and_untrusted_anchor_paths_fail(tmp_path: Path) -> None:
    bundle, checkpoint = bundle_fixture(tmp_path)
    (bundle / "database.dump.age").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        verify_backup(bundle, checkpoint)
    with pytest.raises(ValueError, match="outside"):
        verify_backup(bundle, bundle / "checkpoint.json")
    checkpoint.chmod(0o666)
    with pytest.raises(ValueError, match="writable"):
        verify_backup(bundle, checkpoint)
