"""The ``remige health`` command: runs the checks and tells how the application is doing."""

from __future__ import annotations

import argparse
import json

from ...console import Command
from .health import FAIL, OK, WARN, Health, Report

#: how the results read in the terminal.
LABELS = {OK: "ok", WARN: "warning", FAIL: "FAILED"}


class HealthCommand(Command):
    name = "health"
    help = "Check the database, storage, queue, scheduler and the rest; exit with 1 if the app isn't ready"

    def __init__(self, health: Health) -> None:
        self.health = health

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--ready", action="store_true", help="only the critical checks (like /readyz)")
        parser.add_argument("--json", action="store_true", help="the report in JSON (like /healthz)")
        parser.add_argument("--only", metavar="NAMES", help="only these checks, separated by commas")

    def handle(self, args: argparse.Namespace) -> int:
        only = [name.strip() for name in args.only.split(",") if name.strip()] if args.only else None
        try:
            report = self.health.run(only, critical_only=args.ready)
        except ValueError as exc:
            print(f"Error: {exc}")
            return 2
        if args.json:
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        else:
            self._print(report)
        # 1 only if a critical check fails: it's the "not ready" of /readyz
        return 0 if report.ready else 1

    def _print(self, report: Report) -> None:
        if not report.checks:
            print("No checks to run.")
        else:
            width = max(len(check.name) for check in report.checks)
            for check in report.checks:
                timing = f"{check.duration_ms} ms"
                line = f"{check.name:<{width}}  {LABELS[check.status]:<10}  {timing:>7}  {check.detail}"
                print(line.rstrip())
            print()
        print(f"Status: {summary(report)}")


def summary(report: Report) -> str:
    """One line that sums up the report."""
    failed, warned = report.named(FAIL), report.named(WARN)
    if not report.ready:
        return f"NOT READY, not working: {', '.join(failed)}"
    if failed:
        return f"ready, but not working: {', '.join(failed)}"
    if warned:
        return f"ready, with warnings: {', '.join(warned)}"
    return "all ok"


HEALTH_COMMANDS: tuple[type[Command], ...] = (HealthCommand,)
