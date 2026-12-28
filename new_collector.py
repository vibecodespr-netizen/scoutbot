#!/usr/bin/env python3
"""Generate a ready-to-edit collector scaffold.

Usage:
    python new_collector.py --name "crypto_airdrops" --category "Reward" --frequency "every_run"
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
COLLECTORS_DIR = PROJECT_ROOT / "collectors"

TEMPLATE = '''"""{description}"""

from __future__ import annotations

from typing import Optional

from core.base_collector import BaseCollector
from core.models import OpportunityItem


class {class_name}(BaseCollector):
    name = "{name}"
    category = "{category}"
    frequency = "{frequency}"
    description = "{description}"
    priority = 5

    async def collect(self) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        async with self.make_client() as client:
            try:
                response = await self.request_with_retry(client, "GET", "{source_url}")
            except RuntimeError as exc:
                self.log.warning("Source unavailable: %s", exc)
                return items

            soup = self.parse_soup(response.text)
            for card in soup.select("a[href]")[:40]:
                title = card.get_text(strip=True)
                href = card.get("href", "")
                if not title or len(title) < 10:
                    continue
                if href.startswith("/"):
                    href = "{source_url.rstrip('/')}" + href
                try:
                    items.append(OpportunityItem(
                        source_id="{name}-" + href,
                        source_name="{source_domain}",
                        source_url=href,
                        title=title[:300],
                        description="",
                        category=self.category,
                    ))
                except Exception as exc:
                    self.log.warning("Skipping malformed entry: %s", exc)
        self.log.info("Collected %d items", len(items))
        return items
'''

VALID_FREQUENCIES = {"every_run", "daily", "weekly"}


def to_snake_case(name: str) -> str:
    snake = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return re.sub(r"_+", "_", snake)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a ScoutBot collector scaffold")
    parser.add_argument("--name", required=True, help="Collector name, e.g. crypto_airdrops")
    parser.add_argument("--category", required=True, help="Category label shown in reports")
    parser.add_argument("--frequency", default="every_run", choices=sorted(VALID_FREQUENCIES))
    parser.add_argument("--source-url", default="https://example.com/listings",
                        help="Primary listing URL to fetch")
    parser.add_argument("--description", default="", help="One-line description")
    args = parser.parse_args()

    snake = to_snake_case(args.name)
    if not snake or snake[0].isdigit():
        print("Error: --name must contain at least one letter, e.g. 'crypto_airdrops'", file=sys.stderr)
        return 2
    if args.frequency not in VALID_FREQUENCIES:
        print(f"Error: --frequency must be one of {sorted(VALID_FREQUENCIES)}", file=sys.stderr)
        return 2

    target = COLLECTORS_DIR / f"{snake}.py"
    if target.exists():
        print(f"Error: {target} already exists; refusing to overwrite.", file=sys.stderr)
        return 1

    class_name = "".join(part.capitalize() for part in snake.split("_")) + "Collector"
    domain = re.sub(r"^https?://|/.*$", "", args.source_url) or "example.com"
    description = args.description or f"Collects {args.category} opportunities from {domain}"

    content = TEMPLATE.format(
        class_name=class_name,
        name=snake,
        category=args.category.replace('"', "'"),
        frequency=args.frequency,
        description=description.replace('"', "'"),
        source_url=args.source_url,
        source_domain=domain,
    )
    COLLECTORS_DIR.mkdir(exist_ok=True)
    target.write_text(content, encoding="utf-8")
    print(f"Created {target}")
    print("The collector is discovered automatically on the next run. Try:")
    print(f"  python main.py --collector {snake}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
