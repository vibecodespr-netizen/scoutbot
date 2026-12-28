#!/usr/bin/env python3
"""ScoutBot - autonomous personal opportunity intelligence platform.

Runs collectors, scores and verifies opportunities, deduplicates against the
database, and generates markdown/HTML reports.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from pathlib import Path

from core.config import get_settings
from core.database import Database
from core.deduplication import DuplicateIndex
from core.logging_config import setup_logging
from core.models import OpportunityItem, utcnow
from core.notifications import NotificationManager
from core.plugin_loader import PluginLoader
from core.reporting import ReportBuilder
from core.scheduler import NAIROBI, is_due, now_nairobi
from core.scoring import ScoringEngine, score_opportunity
from core.tracking import ApplicationTracker
from core.verification import VerificationEngine

SETTINGS = get_settings()


async def run_pipeline(
    db: Database,
    only_collector: str | None = None,
    force_frequency: bool = False,
    skip_notifications: bool = False,
) -> int:
    logger = None  # module-level logging used below
    import logging
    log = logging.getLogger("scoutbot.run")

    settings = SETTINGS
    settings.ensure_directories()
    db.initialize()

    loader = PluginLoader()
    discovery = loader.discover()
    if only_collector:
        target = loader.get(only_collector)
        if target is None:
            log.error("Collector %r not found or disabled", only_collector)
            return 1
        collectors_to_run = [target]
    else:
        collectors_to_run = sorted(
            discovery.registered, key=lambda c: (c.priority, c.name)
        )

    # Register metadata + decide which are due.
    selected: list = []
    for collector in collectors_to_run:
        db.register_collector(
            collector.name, collector.category, collector.frequency,
            collector.description, collector.enabled,
        )
        last_success = db.get_last_run_time(collector.name)
        if force_frequency or only_collector or is_due(collector.frequency, last_success):
            selected.append(collector)
        else:
            log.info("Skipping %s (frequency=%s, last success %s)",
                     collector.name, collector.frequency, last_success)

    log.info("Running %d/%d collectors", len(selected), len(collectors_to_run))
    semaphore = asyncio.Semaphore(settings.collector_concurrency)
    engine = ScoringEngine()
    verifier = VerificationEngine()
    duplicate_index = DuplicateIndex.from_items(db.get_opportunities(limit=2000))

    new_items: list[OpportunityItem] = []
    update_records: list[dict] = []
    run_summary_rows: list[dict] = []
    failed_collectors: list[str] = []

    async def run_one(collector) -> None:
        async with semaphore:
            run_id = db.record_run_start(collector.name)
            items_found = new_count = updated_count = 0
            error_message = None
            success = False
            try:
                items = await collector.collect()
                items_found = len(items)
                for item in items:
                    item.verification_status = verifier.verify(item).status
                    score_opportunity(item, engine)
                    outcome, change = db.save_opportunity(item)
                    if outcome == "new":
                        new_count += 1
                        item.metadata["is_new"] = True
                        new_items.append(item)
                        duplicate_index.add(item)
                    elif outcome == "updated":
                        updated_count += 1
                        if change:
                            update_records.append(change)
                db.record_run_end(run_id, True, items_found, new_count, updated_count)
                success = True
            except Exception as exc:
                error_message = f"{exc.__class__.__name__}: {exc}"
                db.record_run_end(run_id, False, items_found, new_count, updated_count, error_message)
                log.error("Collector %s failed: %s", collector.name, error_message)

            status_text = "ok" if success else "FAILED"
            run_summary_rows.append({
                "name": collector.name, "status": status_text,
                "items": items_found, "new": new_count,
            })
            if not success:
                failed_collectors.append(collector.name)

    await asyncio.gather(*(run_one(c) for c in selected))

    # Verification pass on existing rows: flag expired deadlines.
    expired_count = 0
    now = utcnow()
    for stored in db.get_opportunities(limit=2000):
        if stored.status in ("expired", "rejected", "accepted"):
            continue
        if stored.application_deadline and stored.application_deadline < now:
            stored.status = "expired"
            db.save_opportunity(stored)
            expired_count += 1

    # Score all stored items for the report.
    all_scored = db.get_opportunities(limit=500)
    for stored in all_scored:
        score_opportunity(stored, engine)

    # Reports.
    report_builder = ReportBuilder(settings.report_directory)
    summary = {
        "timestamp": now_nairobi().strftime("%d %b %Y %H:%M EAT"),
        "sources_checked": len(selected) - len(failed_collectors),
        "collector_runs": run_summary_rows,
        "failed_collectors": failed_collectors,
        "total_items": len(all_scored),
        "new_count": len(new_items),
        "high_priority_count": sum(1 for i in all_scored if (i.priority_score or 0) >= 75),
        "kenya_eligible_count": sum(1 for i in all_scored if i.kenya_eligible is True),
        "updated_count": len(update_records),
    }
    markdown_text = report_builder.build_markdown(
        new_items, all_scored, summary, update_records, failed_collectors
    )
    html_text = report_builder.build_html(all_scored, summary)
    paths = report_builder.write_reports(markdown_text, html_text)
    db.save_report(paths["markdown"], paths["html"], len(new_items),
                   summary["high_priority_count"])
    db.set_last_reported([i.fingerprint for i in new_items])
    summary["report_path"] = paths["markdown"]
    log.info("Report written: %s", paths["markdown"])

    # Notifications (optional; never fatal).
    if not skip_notifications:
        tracker = ApplicationTracker(db)
        summary["urgent_deadlines"] = [
            {"title": r["title"][:60],
             "deadline": r["application_deadline"][:10]}
            for r in tracker.deadline_reminders(7)[:3]
        ]
        try:
            manager = NotificationManager(settings)
            results = await manager.send(summary)
            for channel, ok in results.items():
                db.save_notification(channel, summary["timestamp"])
                log.info("Notification via %s: %s", channel, "sent" if ok else "failed")
        except Exception as exc:
            log.error("Notification dispatch failed: %s", exc)

    log.info(
        "Run complete: %d new, %d updated, %d high priority, %d failed collectors",
        len(new_items), len(update_records), summary["high_priority_count"], len(failed_collectors),
    )
    return 0 if not failed_collectors else 0  # partial failure is not fatal


def cmd_status(db: Database) -> int:
    db.initialize()
    stats = db.stats()
    print("ScoutBot status")
    print("=" * 50)
    print(f"Total opportunities: {stats['total']}")
    print(f"Kenya-eligible:      {stats['kenya_eligible']}")
    print(f"High priority (75+): {stats['high_priority']}")
    print(f"Expired:             {stats['expired']}")
    print(f"Applications:        {stats['applications']}")
    print(f"Collector runs:      {stats['runs']}")
    print(f"Reports generated:   {stats['reports']}")
    print()
    print("By category:")
    for category, count in stats["by_category"].items():
        print(f"  {category:<25} {count}")
    print()
    print("Collector health:")
    for row in db.collector_state():
        state = "ok" if row["last_success"] == 1 else ("failed" if row["last_success"] == 0 else "not run")
        print(f"  {row['name']:<25} {state:<10} last items: {row['last_items'] or 0}")
    return 0


def cmd_list_collectors() -> int:
    loader = PluginLoader()
    discovery = loader.discover()
    print("Registered collectors:")
    for collector in sorted(discovery.registered, key=lambda c: c.name):
        print(f"  {collector.name:<25} {collector.category:<20} {collector.frequency:<10} {'enabled' if collector.enabled else 'disabled'}")
    if discovery.disabled:
        print("Disabled:")
        for registration in discovery.disabled:
            print(f"  {registration.name}")
    if discovery.failed:
        print("Failed:")
        for registration in discovery.failed:
            print(f"  {registration.name}: {registration.error}")
    return 0


def cmd_export(db: Database, fmt: str, output: Path | None) -> int:
    db.initialize()
    rows = db.conn.execute(
        "SELECT title, category, organization, location, country, kenya_eligible, "
        "reward_amount, reward_currency, application_deadline, priority_score, "
        "verification_status, status, source_name, source_url FROM opportunities "
        "ORDER BY priority_score DESC"
    ).fetchall()
    if not rows:
        print("No opportunities to export.")
        return 0
    output = output or SETTINGS.report_directory / f"export_{now_nairobi().strftime('%Y%m%d_%H%M')}.{fmt}"
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([desc[0] for desc in db.conn.execute(
            "SELECT title, category, organization, location, country, kenya_eligible, "
            "reward_amount, reward_currency, application_deadline, priority_score, "
            "verification_status, status, source_name, source_url FROM opportunities LIMIT 0").description])
        writer.writerows(rows)
    print(f"Exported {len(rows)} opportunities to {output}")
    return 0


def cmd_backup(db: Database) -> int:
    db.initialize()
    target = db.backup(SETTINGS.backup_directory)
    print(f"Backup created: {target}")
    return 0


def cmd_track(db: Database, args: argparse.Namespace) -> int:
    db.initialize()
    tracker = ApplicationTracker(db)
    if args.track_command == "update":
        ok = tracker.update_status(args.opportunity_id, args.status)
        return 0 if ok else 1
    if args.track_command == "list":
        applications = db.get_applications()
        if not applications:
            print("No tracked applications yet. Use 'track update' on an opportunity id.")
            return 0
        for app in applications:
            print(f"[{app['status']:<12}] {app['title'][:60]} ({app['category']})")
        return 0
    if args.track_command == "search":
        rows = tracker.search(
            category=args.category, min_score=args.min_score,
            deadline_within_days=args.deadline_within_days, keyword=args.keyword,
        )
        for row in rows:
            print(f"[{row['priority_score'] or 0:>3}] {row['title'][:70]} - {row['source_url']}")
        return 0
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scoutbot",
        description="ScoutBot - personal opportunity intelligence platform",
    )
    parser.add_argument("--run", action="store_true", help="Execute all due collectors and generate a report")
    parser.add_argument("--collector", metavar="NAME", help="Execute a single collector by name")
    parser.add_argument("--force-report", action="store_true", help="Generate a report without running collectors")
    parser.add_argument("--list-collectors", action="store_true", help="Show registered collectors")
    parser.add_argument("--status", action="store_true", help="Show database and collector statistics")
    parser.add_argument("--backup", action="store_true", help="Create a database backup")
    parser.add_argument("--test", action="store_true", help="Run the automated test suite")
    parser.add_argument("--export", metavar="FORMAT", choices=["csv"], help="Export opportunities (csv)")
    parser.add_argument("--output", metavar="PATH", help="Export output path")
    parser.add_argument("--force-frequency", action="store_true", help="Run every collector regardless of frequency")
    parser.add_argument("--skip-notifications", action="store_true", help="Do not send notifications this run")

    sub = parser.add_subparsers(dest="track_command")
    track_parser = sub.add_parser("update", help="Update an application's tracking status")
    track_parser.add_argument("opportunity_id")
    track_parser.add_argument("status", choices=sorted({
        "discovered", "shortlisted", "saved", "applied", "assessment",
        "interview", "rejected", "accepted", "expired"}))
    sub.add_parser("list", help="List tracked applications")
    search_parser = sub.add_parser("search", help="Search stored opportunities")
    search_parser.add_argument("--category")
    search_parser.add_argument("--min-score", type=int)
    search_parser.add_argument("--deadline-within-days", type=int)
    search_parser.add_argument("--keyword")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(SETTINGS.log_level)
    db = Database(SETTINGS.database_path)

    try:
        if args.test:
            import pytest
            return pytest.main(["tests/", "-q", "--tb=short"])
        if args.list_collectors:
            return cmd_list_collectors()
        if args.status:
            return cmd_status(db)
        if args.backup:
            return cmd_backup(db)
        if args.export:
            return cmd_export(db, args.export, Path(args.output) if args.output else None)
        if args.track_command:
            return cmd_track(db, args)
        if args.collector:
            return asyncio.run(run_pipeline(db, only_collector=args.collector, force_frequency=True))
        if args.run:
            return asyncio.run(run_pipeline(db, force_frequency=args.force_frequency,
                                            skip_notifications=args.skip_notifications))
        if args.force_report:
            return asyncio.run(run_pipeline(db, force_frequency=False, skip_notifications=True))
        build_parser().print_help()
        return 0
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
