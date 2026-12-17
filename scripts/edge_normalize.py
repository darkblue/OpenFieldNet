"""Operator-approved normalization using the existing offline update transaction."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import uuid
from contextlib import ExitStack, closing
from pathlib import Path

import edge_install as installer
import edge_layout as layout
import edge_pi_config as profiles
import edge_update as update
from edge_channel import catalogue, extract, require
from edge_environment import database_busy, inspect_state


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def owned(path):
    require(
        path.is_absolute()
        and path.resolve() == path
        and not path.is_symlink()
        and (not path.exists() or path.stat().st_uid == os.getuid()),
        f"unsafe path {path}",
    )
    return path


def inventory(api, p, c):
    paths = {p} | {
        f.parent
        for f in layout.xdg("DATA").glob("*/current")
        if f.parent.name.startswith(("ofn", "openfieldnet-edge"))
    }
    for prefix in sorted(paths):
        try:
            owned(prefix)
            cfg = c if p == prefix else c.parent / (prefix.name + ".toml")
            binding = owned(prefix / "maintenance/layout.json")
            if binding.exists():
                cfg = Path(json.loads(binding.read_text())["config"])
            elif len(api.units(prefix)) == 1:
                text = api.units(prefix)[0].read_text().replace("%h", str(Path.home()))
                match = re.search(r"^ExecStart=.* --config (.+) run$", text, re.MULTILINE)
                if match:
                    cfg = Path(match[1])
            item = api.legacy(prefix, owned(cfg))
            item["services"] = [api.service_snapshot(Path(u), prefix, cfg) for u in item["units"]]
            yield item
        except (ValueError, OSError, KeyError, subprocess.SubprocessError):
            yield {"prefix": str(prefix), "state": "UNKNOWN"}


def details(api, p, c):
    owned(p)
    owned(c)
    info = api.legacy(p, c)
    require(
        info["current"]["state"] in ("LEGACY_IDENTIFIED", "LEGACY_UNVERIFIED", "VERIFIED")
        and c.is_file(),
        "select an existing installation and config",
    )
    require(not info["protected"] and not update.running(p), "protected or running installation")
    db = owned(Path(info["database"]))
    require(
        info["schema"] != "INCOMPATIBLE" and not database_busy(db), "incompatible or busy journal"
    )
    if db.parent.exists():
        inspect_state(c, p, idle=False)
    info["files"] = {}
    for path in (
        c,
        p / "update.toml",
        p / "publisher.pem",
        p / "maintenance/layout.json",
        db,
        db.with_name("edge.db-wal"),
    ):
        if owned(path).exists():
            info["files"][str(path)] = installer.digest_file(path)
    for name in info["units"]:
        unit = owned(Path(name))
        snapshot = api.service_snapshot(unit, p, c)
        require(
            snapshot["service"] == "INACTIVE" and snapshot["enabled"] == "DISABLED",
            "stop and disable bound service manually after tests, check overrides",
        )
        info["files"][name] = installer.digest_file(unit)
    return info


def converted(c, state, archived):
    data = tomllib.loads(c.read_text())
    data["storage"]["directory"] = str(state)
    review = []
    for section, keys in {
        "hardware": ["serial", "camera", "scenario", "gnss_replay"],
        "communication": ["mqtt_certs"],
        "diagnostics": ["token_file"],
        "media": ["source"],
    }.items():
        for key in keys:
            value = data.get(section, {}).get(key)
            if value:
                review.append(section + "." + key)
                if "://" not in value:
                    path = (c.parent / value).resolve()
                    require(
                        not any(path.is_relative_to(x) for x in archived),
                        "external dependency inside archived directory",
                    )
                    data[section][key] = str(path)
    encoded = profiles.serialize(data)
    require(tomllib.loads(encoded) == data, "configuration cannot round trip")
    return encoded, review


def plan(api, a, p, c, state, unit, link):
    require(
        (p, c, state, unit, link) == layout.defaults(a.instance), "normalize to standard paths only"
    )
    for path in (p, c, state, unit):
        owned(path)
    layout.check_link(link, p)
    src = owned((a.source or p).absolute())
    config = owned(
        (a.source_config or (c if src == p else c.parent / (src.name + ".toml"))).absolute()
    )
    source = details(api, src, config)
    old = details(api, p, c) if p.exists() else None
    require(old or not (c.exists() or state.exists()), "unrecognized target files")
    require(not unit.exists() or (old and str(unit) in old["units"]), "unit conflict")
    if not unit.exists():
        require(
            api.service_snapshot(unit, p, c)["service"] == "NOT_INSTALLED",
            "unexpected systemd binding",
        )
    if old:
        require(not old["units"] or old["units"] == [str(unit)], "unexpected target unit")
        require(
            not state.exists() or Path(old["database"]).parent == state, "unrelated state at target"
        )
        for file in ("update.toml", "publisher.pem"):
            if (p / file).exists():
                require(
                    (src / file).is_file()
                    and installer.digest_file(p / file) == installer.digest_file(src / file),
                    "conflicting trust policy",
                )
    if src != p:
        for origin in (src, config, Path(source["database"]).parent):
            for target in (p, c, state):
                require(
                    not target.is_relative_to(origin) and not origin.is_relative_to(target),
                    "source and target overlap",
                )
        if old:
            require(Path(source["database"]) != Path(old["database"]), "shared database")
    else:
        require(config == c, "unexpected in-place configuration")
    require(
        source["current"].get("state") == "VERIFIED" or not (src / "publisher.pem").exists(),
        "review unverified publisher externally",
    )
    index = (a.candidate_index or api.BASE / "release-index.json").absolute()
    policy = update.policy(src / "update.toml")
    pin = (
        None if (src / "update.toml").exists() and policy["require_signature"] else a.unsigned_index
    )
    doc, row, trust = catalogue(index, policy["channel"], src / "publisher.pem", pin)
    with tempfile.TemporaryDirectory() as scratch:
        extract(index.parent / row["file"], Path(scratch), doc, row)
    version = source["current"].get("package", {}).get("version")
    require(
        not version or update.version(version) <= update.version(doc["version"]),
        "no downgrade via normalization",
    )
    encoded, review = converted(config, state, [p, c, state])
    return {
        "source": source,
        "occupied": old,
        "target": [str(x) for x in (p, c, state, unit, link)],
        "database": str(state / "edge.db"),
        "backup": "SQLite backup + sibling archives, no relocated venv activation",
        "handover": "install and start manually after checks",
        "recovery": "recover by transaction before activating service",
        "features": source["current"].get("features", a.features),
        "external_fields": review,
        "config_digest": digest(encoded),
        "index": str(index),
        "index_digest": installer.digest_file(index),
        "version": doc["version"],
        "asset": row,
        "trust": trust,
        "existing_link": link.is_symlink(),
    }, encoded


def count(db):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
        require(con.execute("PRAGMA quick_check").fetchall() == [("ok",)], "database integrity")
        return {
            name: con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for (name,) in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('observations','events')"
            )
        }


def sibling(path, tx, kind):
    return path.with_name(f".{path.name}.{tx}.{kind}")


def restore(journal, record, paths):
    tx = journal.parent.name
    p, c, state, unit, link = paths
    require(
        record["plan"]["target"] == list(map(str, paths))
        and record["state"] not in ("COMPLETED", "RESTORED"),
        "transaction not recoverable",
    )
    require(
        not update.protected(p) and not unit.is_symlink() and not database_busy(state / "edge.db"),
        "stop workload and review service",
    )
    layout.check_link(link, p)
    for path in (p, c, state):
        owned(path)
    if unit.exists():
        import edge_setup

        require(
            str(unit) in (record["plan"].get("occupied") or {}).get("units", [])
            and edge_setup.service_snapshot(unit, p, c)["service"] == "INACTIVE",
            "unexpected or active unit during recovery",
        )
    for path in (link, state, c, p):
        backup = sibling(path, tx, "original")
        if backup.exists():
            owned(backup)
        elif str(path) in record["originals"]:
            continue
        if record["state"] == "REBUILD" and (path.exists() or path.is_symlink()):
            failed = sibling(path, tx, "interrupted")
            require(not os.path.lexists(failed), "preserve interrupted tree")
            path.rename(failed)
        if backup.exists():
            require(not os.path.lexists(path), "restore conflict")
            backup.rename(path)
    layout.atomic(journal, dict(record, state="RESTORED"))


def rebuild(journal, record, paths, encoded, a):
    p, c, state, unit, link = paths
    tx = journal.parent.name
    proposal = record["plan"]
    src = Path(proposal["source"]["prefix"])
    db = Path(proposal["source"]["database"])
    for name in ("publisher.pem", "update.toml"):
        if (src / name).exists():
            shutil.copyfile(src / name, journal.parent / name)
            require(
                installer.digest_file(journal.parent / name)
                == proposal["source"]["files"][str(src / name)],
                "policy changed",
            )
    snapshot = journal.parent / "edge.db"
    for target in (p, state, journal.parent):
        disk = next(x for x in (target, *target.parents) if x.exists())
        required = update.BUDGET + sum(x.stat().st_size for x in db.parent.glob("edge.db*")) * 4
        require(shutil.disk_usage(disk).free > required, "insufficient snapshot and rebuild space")
    if db.exists():
        update.backup(db, snapshot)
        record["counts"] = count(snapshot)
        require(record["counts"] == count(db), "journal changed")
    layout.atomic(journal, record)
    for path in (p, c, state):
        if str(path) in record["originals"]:
            dest = sibling(path, tx, "original")
            require(not os.path.lexists(dest), "archive collision")
            path.rename(dest)
    record["state"] = "REBUILD"
    layout.atomic(journal, record)
    p.mkdir(parents=True)
    c.parent.mkdir(parents=True, exist_ok=True)
    with c.open("x") as f:
        f.write(encoded)
    state.mkdir(parents=True, mode=0o700)
    if snapshot.exists():
        update.backup(snapshot, state / "edge.db")
    for name in ("publisher.pem", "update.toml"):
        if (journal.parent / name).exists():
            shutil.copyfile(journal.parent / name, p / name)
    cmd = [
        sys.executable,
        "-I",
        "-B",
        Path(__file__).with_name("edge_update.py"),
        "install",
        "--prefix",
        p,
        "--config",
        c,
        "--features",
        proposal["features"],
        "--index",
        proposal["index"],
        "--approve",
        proposal["asset"]["manifest_sha256"],
    ]
    if proposal["trust"] == "UNSIGNED":
        cmd += ["--unsigned-index", a.unsigned_index, "--allow-unsigned-candidate"]
    if unit.exists():
        cmd += ["--unit", unit]
    subprocess.run(cmd, check=True)
    inspect_state(c, p)
    if snapshot.exists():
        require(count(state / "edge.db") == record["counts"], "journal mismatch")
    layout.bind(p, c, unit, link)
    layout.atomic(journal, dict(record, state="COMPLETED"))


def dispatch(a, p, c, state, unit, link, api):
    if a.action == "inspect":
        print(json.dumps(list(inventory(api, p, c)), indent=None if a.json else 2))
        return 0
    root = owned(layout.xdg("DATA") / ".ofn-normalizations")
    paths = (p, c, state, unit, link)
    if a.action == "normalize":
        proposal, encoded = plan(api, a, *paths)
        key = digest(proposal)
        print(json.dumps({"plan": proposal, "approve": key}), flush=True)
        if a.dry_run or a.preflight_only:
            return 0
        require(
            not proposal["external_fields"] or a.review_external,
            "review external references and pass --review-external",
        )
        require(a.approve == key, "approve exact plan digest")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    require(not root.stat().st_mode & 0o077, "private journal required")
    with ExitStack() as stack:
        stack.enter_context(layout.lock(root / "lock"))
        if a.action == "recover":
            require(
                re.fullmatch("[a-f0-9]{32}", a.transaction or "")
                and not a.dry_run
                and not a.preflight_only,
                "select interrupted transaction",
            )
            journal = owned(root / a.transaction / "journal.json")
            record = json.loads(journal.read_text())
            require(
                paths == layout.defaults(a.instance) and a.approve == digest(record["plan"]),
                "approve original plan",
            )
            if p.exists():
                stack.enter_context(layout.lock(p / ".install.lock"))
            restore(journal, record, paths)
            print(json.dumps({"state": "RESTORED"}))
            return 0
        for prior in root.glob("*/journal.json"):
            past = json.loads(owned(prior).read_text())
            require(
                past["state"] in ("RESTORED", "COMPLETED") or past["plan"]["target"][0] != str(p),
                f"recover transaction {prior.parent.name} first",
            )
        for target in sorted({Path(proposal["source"]["prefix"]), p}):
            if target.exists():
                stack.enter_context(layout.lock(target / ".install.lock"))
        require(plan(api, a, *paths)[0] == proposal, "plan changed")
        tx = uuid.uuid4().hex
        journal = root / tx / "journal.json"
        journal.parent.mkdir()
        record = {
            "state": "ARCHIVE",
            "plan": proposal,
            "originals": [str(x) for x in (p, c, state, link) if os.path.lexists(x)],
        }
        print(json.dumps({"transaction": tx, "approve": key}), flush=True)
        rebuild(journal, record, paths, encoded, a)
        print(
            json.dumps(
                {
                    "transaction": tx,
                    "state": "COMPLETED",
                    "service": "SERVICE_PENDING",
                    "counts": record.get("counts"),
                }
            )
        )
        return 0
