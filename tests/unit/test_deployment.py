from pathlib import Path

import pytest
from dotenv import dotenv_values

from enterprise_hybrid_rag.deployment import PASSWORD_KEYS, initialize, validate

IMAGE = "ghcr.io/jaisato/enterprise-hybrid-rag@sha256:" + "a" * 64


def test_initialize_private_distinct_credentials_and_preserve_existing(tmp_path: Path) -> None:
    target = tmp_path / "env"
    initialize(target, IMAGE, "rag.example.org")
    values = dict(dotenv_values(target))
    assert not validate(values)
    assert target.stat().st_mode & 0o777 == 0o600
    assert len({values[key] for key in PASSWORD_KEYS}) == 4
    original = target.read_bytes()
    with pytest.raises(FileExistsError):
        initialize(target, IMAGE, "rag.example.org")
    assert target.read_bytes() == original
    link = tmp_path / "symlink"
    link.symlink_to(target)
    with pytest.raises(FileExistsError):
        initialize(link, IMAGE, "rag.example.org")
    assert target.read_bytes() == original


@pytest.mark.parametrize(
    "change",
    [
        {"APP_IMAGE": "ghcr.io/jaisato/enterprise-hybrid-rag:latest"},
        {"PUBLIC_HOST": "https://rag.example.org"},
        {"PUBLIC_HOST": "127.0.0.1"},
        {"PUBLIC_HOST": "localhost"},
        {"POSTGRES_PASSWORD": "weak"},
        {"LLM_BASE_URL": "https://provider.example/v1"},
        {"LLM_API_KEY": "private-key"},
        {"LLM_TIMEOUT_SECONDS": "0"},
        {"LLM_MAX_CONCURRENCY": "9"},
        {"LLM_TOKEN_PARAMETER": "invalid"},
        {"LLM_MAX_OUTPUT_TOKENS": "9000"},
        {"ANSWER_MIN_RERANK_SCORE": "nan"},
    ],
)
def test_reject_unsafe_inputs(tmp_path: Path, change: dict[str, str]) -> None:
    target = tmp_path / "env"
    initialize(target, IMAGE, "rag.example.org")
    values = dict(dotenv_values(target)) | change
    assert validate(values)
    values = dict(dotenv_values(target))
    values["RAG_APP_PASSWORD"] = values["POSTGRES_PASSWORD"]
    assert validate(values)


def test_local_drill_is_explicit_and_bad_init_does_not_write(tmp_path: Path) -> None:
    target = tmp_path / "env"
    with pytest.raises(ValueError):
        initialize(target, IMAGE, "localhost")
    assert not target.exists()
    initialize(target, IMAGE, "localhost", allow_local=True)
    assert not validate(dict(dotenv_values(target)), allow_local=True)


def test_cli_rejects_public_environment_file_without_printing_secrets(
    tmp_path, monkeypatch, capsys
):
    from enterprise_hybrid_rag.deployment import main

    target = tmp_path / "env"
    monkeypatch.setattr(
        "sys.argv",
        [
            "deployment",
            "init",
            "--env-file",
            str(target),
            "--image",
            IMAGE,
            "--host",
            "rag.example.org",
        ],
    )
    main()
    monkeypatch.setattr("sys.argv", ["deployment", "check", "--env-file", str(target)])
    main()
    target.chmod(0o644)
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    output = capsys.readouterr()
    assert "Deployment configuration rejected" in output.err
    assert dotenv_values(target)["POSTGRES_PASSWORD"] not in output.out + output.err


def test_preflight_uses_file_defaults_instead_of_process_environment(tmp_path, monkeypatch):
    target = tmp_path / "env"
    initialize(target, IMAGE, "rag.example.org")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "0")
    assert not validate(dict(dotenv_values(target)))


def test_candidate_preflight_does_not_rewrite_environment(tmp_path, monkeypatch):
    from enterprise_hybrid_rag.deployment import main

    target = tmp_path / "env"
    initialize(target, IMAGE, "rag.example.org")
    original = target.read_bytes()
    monkeypatch.setattr(
        "sys.argv",
        [
            "deployment",
            "check",
            "--env-file",
            str(target),
            "--image",
            "ghcr.io/jaisato/enterprise-hybrid-rag:latest",
        ],
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    assert target.read_bytes() == original
