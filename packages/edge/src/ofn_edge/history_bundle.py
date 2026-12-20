"""Portable sealed history bundles. Archives are read without extracting paths."""

import hashlib
import json
import re
import shutil
import stat
import zipfile
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path

from . import gnss_store as journal
from .history_lifecycle import SESSION, lease, session_info
from .protocols import PROTOCOLS

MAX_BYTES = 512 * journal.MIB
MAX_MEMBERS = 4096
ROW_BYTES = 256 * 1024
FILE = re.compile(
    r"session/(?:session\.json|summary\.json|events\.jsonl|recovery\.json|"
    r"segment-[0-9]{7,12}\.(?:ubx|crsf|mavlink|rid|idx|json))"
)
IDENTITY = re.compile(r"[A-Za-z0-9_-]{1,63}")


def encode(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def make_bundle(
    folder: Path, fmt: journal.JournalFormat, target: Path, rows: Iterable[dict]
) -> dict:
    if target.resolve().is_relative_to(folder.resolve()):
        raise ValueError("export outside the original session")
    with lease(folder):
        entry = session_info(folder, fmt)
        if entry["state"] != "SEALED" or not journal.verify(folder, fmt):
            raise ValueError("a complete verified sealed session is required")
        originals = sorted(p for p in folder.iterdir() if FILE.fullmatch("session/" + p.name))
        sizes = sum(p.stat().st_size for p in originals)
        if sizes >= MAX_BYTES or len(originals) + 2 > MAX_MEMBERS:
            raise ValueError("bundle exceeds managed archive limit")
        with target.open("xb") as output:
            try:
                with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
                    members = {}
                    for path in originals:
                        name = "session/" + path.name
                        members[name] = {"bytes": path.stat().st_size, "sha256": journal.sha(path)}
                        archive.write(path, name)
                    count = length = 0
                    digest = hashlib.sha256()
                    with archive.open("observations.jsonl", "w", force_zip64=True) as stream:
                        for row in rows:
                            raw = encode(row) + b"\n"
                            length += len(raw)
                            if len(raw) > ROW_BYTES or length + sizes > MAX_BYTES:
                                raise ValueError("derived data exceed bundle limit")
                            stream.write(raw)
                            digest.update(raw)
                            count += 1
                    if count != entry["rows"]:
                        raise ValueError("projection count differs from the seal")
                    members["observations.jsonl"] = {"bytes": length, "sha256": digest.hexdigest()}
                    manifest = {
                        "schema": 1,
                        "scope": "FULL_SEALED_SESSION",
                        "session": entry | {"integrity": "VERIFIED"},
                        "members": members,
                    }
                    archive.writestr("manifest.json", encode(manifest))
            except Exception:
                target.unlink()
                raise
    return {"bytes": target.stat().st_size, "sha256": journal.sha(target), "manifest": manifest}


def parse_time(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("explicit time basis required")
    return result


def rows(archive: zipfile.ZipFile) -> Iterator[dict]:
    with archive.open("observations.jsonl") as stream:
        while line := stream.readline(ROW_BYTES + 1):
            if len(line) > ROW_BYTES or not line.endswith(b"\n"):
                raise ValueError("invalid observation row size")
            row = json.loads(line)
            if not isinstance(row, dict):
                raise TypeError("invalid observation row")
            yield row


def verify_bundle(path: Path) -> dict:
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        names = {m.filename for m in members}
        if (
            not 3 <= len(members) <= MAX_MEMBERS
            or len(names) != len(members)
            or sum(m.file_size for m in members) > MAX_BYTES
            or any(
                m.flag_bits & 1
                or stat.S_ISLNK(m.external_attr >> 16)
                or m.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or m.filename not in ("manifest.json", "observations.jsonl")
                and not FILE.fullmatch(m.filename)
                for m in members
            )
        ):
            raise ValueError("invalid archive layout or quota")
        if archive.getinfo("manifest.json").file_size > 2 * journal.MIB:
            raise ValueError("archive manifest too large")
        manifest = json.loads(archive.read("manifest.json"))
        entry = manifest["session"]
        if (
            manifest["schema"] != 1
            or manifest["scope"] != "FULL_SEALED_SESSION"
            or not SESSION.fullmatch(entry["session_id"])
            or not IDENTITY.fullmatch(entry["node_id"])
            or not IDENTITY.fullmatch(entry["device_id"])
            or entry["protocol"] not in PROTOCOLS
            or entry["state"] != "SEALED"
            or type(entry["rows"]) is not int
            or entry["rows"] < 0
            or parse_time(entry["ended_at"]) < parse_time(entry["started_at"])
            or set(manifest["members"]) | {"manifest.json"} != names
        ):
            raise ValueError("invalid history manifest")
        for name, expected in manifest["members"].items():
            info = archive.getinfo(name)
            with archive.open(info) as stream:
                digest = hashlib.sha256()
                for block in iter(lambda: stream.read(128 * 1024), b""):
                    digest.update(block)
                actual = digest.hexdigest()
            if info.file_size != expected["bytes"] or actual != expected["sha256"]:
                raise ValueError("archive checksum mismatch")
        for name in ("session/session.json", "session/summary.json"):
            if archive.getinfo(name).file_size > 2 * journal.MIB:
                raise ValueError("oversized session metadata")
        source = json.loads(archive.read("session/session.json"))
        summary = json.loads(archive.read("session/summary.json"))
        if (
            summary["state"] != "SEALED"
            or summary.get("indexed") != entry["rows"]
            or source["session_id"] != entry["session_id"]
            or source["node_id"] != entry["node_id"]
            or source["receiver_id"] != entry["device_id"]
            or source.get("protocol", "gnss") != entry["protocol"]
            or source["started_at"] != entry["started_at"]
        ):
            raise ValueError("archive identity differs from session metadata")
        seals = summary["sealed_files"]
        if not seals or set(seals) != {
            name.removeprefix("session/")
            for name in names
            if name.startswith("session/segment-") and name.endswith(".json")
        }:
            raise ValueError("incomplete original seals")
        expected_wire = 0
        sealed_members: set[str] = set()
        extension = {"gnss": ".ubx", "crsf": ".crsf", "mavlink": ".mavlink", "remoteid": ".rid"}[
            entry["protocol"]
        ]
        for seal_name, digest in seals.items():
            seal_path = "session/" + seal_name
            if (
                archive.getinfo(seal_path).file_size > ROW_BYTES
                or manifest["members"][seal_path]["sha256"] != digest
            ):
                raise ValueError("invalid segment manifest")
            segment = json.loads(archive.read(seal_path))
            raw = "session/" + segment["file"]
            index = raw.removesuffix(extension) + ".idx"
            if (
                raw != seal_path.removesuffix(".json") + extension
                or segment["state"] != "SEALED"
                or manifest["members"][raw]
                != {"bytes": segment["bytes"], "sha256": segment["sha256"]}
                or manifest["members"][index]["sha256"] != segment["index_sha256"]
            ):
                raise ValueError("invalid segment chain")
            sealed_members.update((raw, index, seal_path))
            expected_wire += segment["bytes"]
        if expected_wire != entry["raw_bytes"] or sealed_members != {
            name for name in names if name.startswith("session/segment-")
        }:
            raise ValueError("invalid or unsealed segment set")
        if extension == ".rid":
            from .remoteid import Stream

            for name in sorted(name for name in sealed_members if name.endswith(extension)):
                decoder = Stream()
                with archive.open(name) as stream:
                    for block in iter(lambda: stream.read(64 * 1024), b""):
                        if any(row[3] != "OK" for row in decoder.feed(block)):
                            raise ValueError("unexpected content in Remote ID position volume")
                if decoder.buf:
                    raise ValueError("incomplete Remote ID position volume")
        return manifest


def copy_member(archive: zipfile.ZipFile, name: str, target) -> None:
    with archive.open(name) as stream:
        shutil.copyfileobj(stream, target, 128 * 1024)
