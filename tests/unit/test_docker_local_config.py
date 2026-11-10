import importlib.util
from pathlib import Path

import pytest

path = Path(__file__).resolve().parents[2] / "scripts/init-local-env.py"
spec = importlib.util.spec_from_file_location("docker_local_config", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_private_distinct_credentials_and_idempotency(tmp_path):
    target = tmp_path / ".env.local"
    module.initialize(target)
    before = target.read_bytes()
    values = dict(line.split("=", 1) for line in before.decode().splitlines() if "=" in line)
    passwords = [value for key, value in values.items() if key.endswith("PASSWORD")]
    assert len(passwords) == len(set(passwords)) == 4
    assert all(len(value) == 48 for value in passwords)
    assert target.stat().st_mode & 0o777 == 0o600
    module.initialize(target)
    assert target.read_bytes() == before
    target.chmod(0o644)
    with pytest.raises(ValueError, match="private"):
        module.initialize(target)


def test_rejects_symlink_or_invalid_ports_without_writing(tmp_path, monkeypatch):
    target = tmp_path / "target"
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        module.initialize(link)
    monkeypatch.setenv("LOCAL_API_PORT", "70000")
    with pytest.raises(ValueError, match="ports"):
        module.initialize(target)
    assert not target.exists()
    monkeypatch.setenv("LOCAL_API_PORT", "55432")
    with pytest.raises(ValueError, match="distinct"):
        module.initialize(target)
    assert not target.exists()
