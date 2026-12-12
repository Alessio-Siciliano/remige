"""Il comando ``remige health``: esegue i controlli e dice com'è messa l'applicazione."""

from __future__ import annotations

import argparse
import json

from ...console import Command
from .health import FAIL, OK, WARN, Health, Report

#: come si leggono gli esiti nel terminale.
LABELS = {OK: "ok", WARN: "attenzione", FAIL: "FALLITO"}


class HealthCommand(Command):
    name = "health"
    help = "Controlla database, storage, coda, scheduler e il resto; esce con 1 se l'app non è pronta"

    def __init__(self, health: Health) -> None:
        self.health = health

    @classmethod
    def configure(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--ready", action="store_true", help="solo i controlli critici (come /readyz)")
        parser.add_argument("--json", action="store_true", help="il report in JSON (come /healthz)")
        parser.add_argument("--only", metavar="NOMI", help="solo questi controlli, separati da virgole")

    def handle(self, args: argparse.Namespace) -> int:
        only = [name.strip() for name in args.only.split(",") if name.strip()] if args.only else None
        try:
            report = self.health.run(only, critical_only=args.ready)
        except ValueError as exc:
            print(exc)
            return 2
        if args.json:
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        else:
            self._print(report)
        # 1 solo se un controllo critico fallisce: è il "non pronto" di /readyz
        return 0 if report.ready else 1

    def _print(self, report: Report) -> None:
        if not report.checks:
            print("Nessun controllo da eseguire.")
        else:
            width = max(len(check.name) for check in report.checks)
            for check in report.checks:
                timing = f"{check.duration_ms} ms"
                line = f"{check.name:<{width}}  {LABELS[check.status]:<10}  {timing:>7}  {check.detail}"
                print(line.rstrip())
            print()
        print(f"Stato: {summary(report)}")


def summary(report: Report) -> str:
    """Una riga che riassume il report."""
    failed, warned = report.named(FAIL), report.named(WARN)
    if not report.ready:
        return f"NON PRONTA, non funziona: {', '.join(failed)}"
    if failed:
        return f"pronta, ma non funziona: {', '.join(failed)}"
    if warned:
        return f"pronta, con avvisi: {', '.join(warned)}"
    return "tutto ok"


HEALTH_COMMANDS: tuple[type[Command], ...] = (HealthCommand,)
