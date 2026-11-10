"""Create private Docker-only local configuration; preserve existing installations."""

import os
import secrets
from pathlib import Path


def initialize(target: Path) -> None:
    if target.is_symlink():
        raise ValueError("Local environment must not be a symlink")
    if target.exists():
        if target.stat().st_mode & 0o077:
            raise ValueError("Local environment must have private permissions (chmod 600)")
        print("Existing local configuration preserved.")
        return
    values = {"POSTGRES_USER": "rag", "POSTGRES_DB": "rag"}
    for name in (
        "POSTGRES_PASSWORD",
        "RAG_APP_PASSWORD",
        "RAG_MIGRATOR_PASSWORD",
        "RAG_WORKER_PASSWORD",
    ):
        values[name] = secrets.token_hex(24)
    for name, default in (("API_PORT", 8000), ("DATABASE_PORT", 55432), ("OLLAMA_PORT", 11435)):
        port = int(os.environ.get("LOCAL_" + name, default))
        if not 1 <= port <= 65535:
            raise ValueError("Local ports must be between 1 and 65535")
        values[name] = str(port)
    if len({values[key] for key in ("API_PORT", "DATABASE_PORT", "OLLAMA_PORT")}) != 3:
        raise ValueError("Local ports must be distinct")
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as output:
        output.write("# Generated local Docker configuration. Do not commit.\n")
        output.write("\n".join(f"{key}={value}" for key, value in values.items()) + "\n")
    print("Private local configuration created.")


if __name__ == "__main__":
    initialize(Path(".env.local"))
