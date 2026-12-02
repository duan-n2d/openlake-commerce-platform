from __future__ import annotations

import argparse
import json
from pathlib import Path

from common.metadata import publish_metadata


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=Path("dbt/target/manifest.json"))
    args = parser.parse_args()
    print(json.dumps(publish_metadata(args.manifest), indent=2))


if __name__ == "__main__":
    main()
