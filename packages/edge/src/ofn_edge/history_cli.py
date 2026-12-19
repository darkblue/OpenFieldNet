"""Shared installed local history commands for all serial recorders."""

import heapq
import re
from itertools import chain
from pathlib import Path

from . import gnss_store as journal
from .history_bundle import make_bundle
from .history_lifecycle import SESSION, Retention, catalogue, lease, storage_metrics

ACTIONS = ("catalogue", "storage", "cleanup", "protect", "unprotect", "archive", "audit")


def manage(args, cfg: dict, fmt: journal.JournalFormat):
    from .gnss_cli import rows

    root = cfg["root"]
    journal.private_directory(root)
    action = args.action
    following = args.start if args.start else 0
    if action == "catalogue":
        if not 0 <= following <= 10000:
            raise ValueError("catalogue offset must be 0..10000")
        page = heapq.nsmallest(
            following + min(args.limit, 100) + 1,
            catalogue(root, fmt),
            key=lambda entry: (entry.get("started_at", ""), entry["session_id"]),
        )
        limit = min(args.limit, 100)
        return {
            "entries": page[following : following + limit],
            "next_start": following + limit if len(page) > following + limit else None,
        }
    manager = Retention(root, fmt, cfg)
    if action == "storage":
        return storage_metrics(root, fmt) | {
            "policy": manager.policy(),
            "status": journal.read(root / "status.json")
            if (root / "status.json").exists()
            else None,
        }
    if action == "audit":
        if not manager.audit.is_dir():
            return []
        return [
            journal.read(p)
            for p in heapq.nlargest(
                min(args.limit, 100),
                chain(manager.audit.glob("session-*.json"), manager.audit.glob("policy-*.json")),
                key=lambda path: path.stat().st_mtime_ns,
            )
        ]
    if action == "cleanup":
        if args.approve and args.approve != args.session:
            raise ValueError("approve the exact eligible session ID")
        if args.approve:
            return manager.cycle(args.approve)
        from datetime import UTC, datetime
        from shutil import disk_usage

        return manager.plan(datetime.now(UTC), disk_usage(root).free)
    if not SESSION.fullmatch(args.session or ""):
        raise ValueError("select a session ID")
    folder = root / "sessions" / args.session
    if action in ("protect", "unprotect"):
        if args.approve != args.session:
            raise ValueError("approve the exact session ID")
        if action == "protect" and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.verb or ""):
            raise ValueError("specify a tag")
        with lease(folder, exclusive=True):
            path = folder / "protection.json"
            result = {
                "protected": action == "protect",
                "tags": [args.verb] if action == "protect" else [],
                "observed_at": journal.now(),
            }
            journal.save(path, result)
        return result
    if action == "archive":
        if args.output is None:
            raise ValueError("specify an output ZIP path")

        def pages():
            start = 0
            while page := list(rows(folder, 512, start, fmt)):
                yield from page
                start = page[-1]["sequence_number"] + 1

        return make_bundle(folder, fmt, Path(args.output), pages())
    raise ValueError("unknown history action")
