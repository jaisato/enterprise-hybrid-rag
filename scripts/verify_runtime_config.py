"""Compare effective container environment, including removed deployment overrides."""

import json
import sys
from pathlib import Path


def unchanged(live: list[str], image: list[str], overrides: dict[str, str | None]) -> bool:
    expected = dict(item.split("=", 1) for item in image)
    for key, value in overrides.items():
        if value is None:
            expected.pop(key, None)
        else:
            expected[key] = str(value)
    return dict(item.split("=", 1) for item in live) == expected


if __name__ == "__main__":
    root = Path(sys.argv[1])
    config = json.loads((root / "compose.json").read_text())
    for service in ("api", "worker", "indexer"):
        live = json.loads((root / f"{service}-env.json").read_text())
        image = json.loads((root / f"{service}-image-env.json").read_text())
        if not unchanged(live, image, config["services"][service]["environment"]):
            raise SystemExit(
                "Runtime configuration differs; use a separate configuration change procedure"
            )
