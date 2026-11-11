"""Keep the removed vulnerable evaluation packages out of every locked group."""

import importlib.util
import tomllib
from pathlib import Path

removed = {"ragas", "diskcache"}
packages = {item["name"] for item in tomllib.loads(Path("uv.lock").read_text())["package"]}
if removed & packages or any(importlib.util.find_spec(name) for name in removed):
    raise SystemExit("Vulnerable evaluation dependency remains installed or locked")
print("Ragas and DiskCache are absent from all locked groups and this environment")
