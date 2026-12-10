from argparse import ArgumentParser
from collections import Counter
import csv
from datetime import UTC, datetime
import logging
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from .config import ConfigError, load_rules
from .engine import crawl_sites, utc_text


FIELDS = (
    "scheduled_at", "fetched_at", "site_key", "site_name", "page_name", "page_url",
    "data_item_key", "data_item_name", "data_type", "raw_value", "normalized_value",
    "rule_site_version_id", "status", "error_message",
)


def save_site_batch(site, output_dir, instant):
    filename = f"{site.key}_{instant:%Y%m%dT%H%M%SZ}.csv"
    destination = output_dir / filename
    if destination.is_file():
        return destination, None

    output_dir.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    temp = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", prefix=f".{filename}.", suffix=".tmp",
            dir=output_dir, delete=False,
        ) as stream:
            temp = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            for row in crawl_sites((site,), utc_text(instant)):
                writer.writerow(row)
                counts[row["status"]] += 1
        # Publish a complete file atomically, without replacing an earlier export.
        try:
            destination.hardlink_to(temp)
        except FileExistsError:
            if not destination.is_file():
                raise
            return destination, None
        return destination, counts
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def save_batch(config_dir, output_dir, instant):
    sites = load_rules(config_dir)
    for site in sites:
        if site.enabled:
            yield save_site_batch(site, output_dir, instant)


def main(argv=None):
    started_at = datetime.now(UTC).replace(microsecond=0)
    parser = ArgumentParser(description="Read site YAML rules, fetch static HTML, and write one CSV per enabled site.")
    parser.add_argument("--config-dir", type=Path, default=Path("rules"), help="Directory containing .yaml/.yml files")
    parser.add_argument("--output-dir", type=Path, default=Path("data"), help="Directory for published CSV files")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        exported = False
        for path, counts in save_batch(args.config_dir, args.output_dir, started_at):
            exported = True
            if counts is None:
                print(f"Reused {path}")
            else:
                print(f"Wrote {path} ({sum(counts.values())} rows, {counts['succeeded']} succeeded)")
    except (ConfigError, OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    if not exported:
        print("No enabled sites")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
