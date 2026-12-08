from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
load_dotenv(ROOT / ".env")

from app.config import get_settings  # noqa: E402
from app.ingest.pipeline import ingest_kb  # noqa: E402


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Ingest Wiley KB markdown into Qdrant")
    parser.add_argument(
        "--kb-dir",
        type=Path,
        default=None,
        help="Directory of KB-*.md files (default: data/kb)",
    )
    args = parser.parse_args()
    settings = get_settings()
    if not settings.has_aws_credentials():
        print(
            "ERROR: AWS credentials required for embeddings. "
            "Copy .env.example to .env and set AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY.",
            file=sys.stderr,
        )
        sys.exit(2)

    result = asyncio.run(ingest_kb(args.kb_dir, settings=settings))
    print(result)


if __name__ == "__main__":
    main()
