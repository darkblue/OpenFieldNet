"""Bounded release catalogue, verified downloads and inert extraction."""

import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from edge_install import digest_file, verify

REPO = "darkblue/OpenFieldNet"
WORKFLOW = ".github/workflows/phase-06-edge.yml"
BASE = f"https://github.com/{REPO}/releases/"
ARCH = {"aarch64": "arm64", "x86_64": "amd64"}.get(platform.machine(), "unsupported")
MAX = 128 << 20
BUDGET = 384 << 20


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def version(text):
    require(
        re.fullmatch(r"(?:0|[1-9]\d{0,4})(?:\.(?:0|[1-9]\d{0,4})){2}", text, re.ASCII),
        "invalid numeric version",
    )
    return tuple(map(int, text.split(".")))


def trusted_url(url):
    u = urlsplit(url)
    require(
        u.scheme == "https"
        and u.netloc
        in ("github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"),
        "untrusted download host",
    )


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        trusted_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, dest, limit, sha=None, opener=None):
    require(url.startswith(BASE) and 0 < limit <= MAX, "invalid download target")
    if (
        sha
        and dest.is_file()
        and not dest.is_symlink()
        and dest.stat().st_size == limit
        and digest_file(dest) == sha
    ):
        return
    require(shutil.disk_usage(dest.parent).free > limit + (64 << 20), "insufficient disk space")
    opener = opener or urllib.request.build_opener(Redirects())
    for attempt in range(3):
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
                tmp = Path(f.name)
                with opener.open(url, timeout=12) as response:
                    deadline = time.monotonic() + 180
                    while block := response.read(262144):
                        require(
                            time.monotonic() < deadline and f.tell() + len(block) <= limit,
                            "download limit exceeded",
                        )
                        f.write(block)
                        print(f"\r{f.tell()} / {limit} bytes", file=sys.stderr, end="", flush=True)
                f.flush()
                os.fsync(f.fileno())
            if sha:
                require(
                    tmp.stat().st_size == limit and digest_file(tmp) == sha,
                    "download digest mismatch",
                )
            tmp.replace(dest)
            return
        except OSError:
            if attempt == 2:
                raise ValueError("network or storage unavailable") from None
            time.sleep(attempt + 1)
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)


def catalogue(index, channel, key, pin):
    require(index.stat().st_size <= 65536, "oversized index")
    raw = index.read_bytes()
    sig = index.with_suffix(".sig")
    if sig.exists():
        require(
            key and key.is_file() and sig.stat().st_size == 64, "trusted publisher key required"
        )
        with tempfile.TemporaryDirectory() as folder:
            frozen = Path(folder) / "index"
            frozen.write_bytes(raw)
            require(
                subprocess.run(
                    [
                        "openssl",
                        "pkeyutl",
                        "-verify",
                        "-pubin",
                        "-inkey",
                        str(key),
                        "-rawin",
                        "-in",
                        str(frozen),
                        "-sigfile",
                        str(sig),
                    ],
                    check=False,
                    capture_output=True,
                    timeout=10,
                ).returncode
                == 0,
                "publisher signature invalid",
            )
        trust = "VERIFIED"
    else:
        require(
            channel != "stable" and pin == hashlib.sha256(raw).hexdigest(),
            "signature required or supply exact unsigned candidate index hash",
        )
        print("WARNING: UNSIGNED development/candidate index", file=sys.stderr)
        trust = "UNSIGNED"
    doc = json.loads(raw)
    v = doc["version"]
    version(v)
    require(
        doc["schema"] == 1
        and doc["repository"] == REPO
        and doc["workflow"] == WORKFLOW
        and doc["channel"] == channel
        and doc["tag"] == "v" + v
        and re.fullmatch("[a-f0-9]{40,64}", doc["commit"]),
        "untrusted catalogue identity",
    )
    row = doc["assets"][ARCH]
    require(
        row["file"] == f"ofn-edge-{v}-{ARCH}.zip"
        and type(row["bytes"]) is int
        and 0 < row["bytes"] <= MAX
        and re.fullmatch("[a-f0-9]{64}", row["sha256"]),
        "invalid architecture asset",
    )
    return doc, row, trust


def extract(archive, folder, doc, row):
    require(
        archive.stat().st_size == row["bytes"] and digest_file(archive) == row["sha256"],
        "asset digest mismatch",
    )
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        require(
            0 < len(entries) <= 512 and sum(f.file_size for f in entries) <= BUDGET,
            "archive budget exceeded",
        )
        for f in entries:
            require(
                re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", f.filename)
                and not set(f.filename.split("/")) & {".", ".."}
                and stat.S_IFMT(f.external_attr >> 16) in (0, stat.S_IFREG)
                and f.file_size <= MAX
                and not f.flag_bits & 1,
                "unsafe archive member",
            )
            out = folder / f.filename
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(f) as source, out.open("xb") as target:
                shutil.copyfileobj(source, target, 262144)
    d = verify(folder)
    wheels = {
        wheel["url"].rsplit("/", 1)[-1]: wheel["hash"]
        for dep in tomllib.loads((folder / "uv.lock").read_text())["package"]
        for wheel in dep.get("wheels", [])
    }
    internal = {
        f"ofn_{name}-{d['version']}-py3-none-any.whl"
        for name in ("edge", "protocol", "mavlink", "transport")
    }
    for name, digest in d["files"].items():
        if name.endswith(".whl") and name not in internal:
            require(wheels.get(name) == "sha256:" + digest, "unlocked wheel")
    require(internal <= d["files"].keys(), "missing internal wheel")
    require(
        d["schema"] == 3
        and d["version"] == doc["version"]
        and d["git_commit"] == doc["commit"]
        and d["build_id"] == doc["build_id"]
        and digest_file(folder / "release.json") == row["manifest_sha256"],
        "candidate identity mismatch",
    )
    require(
        d["architecture"] == platform.machine() and sys.version_info[:2] == (3, 12),
        "incompatible platform",
    )
    return d
