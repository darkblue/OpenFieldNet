"""Promote exact main build bytes to a GitHub prerelease. Never execute artifact code."""

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
import tomllib
import zipfile
from pathlib import Path

from edge_channel import BUDGET, MAX, REPO, WORKFLOW, require, version
from edge_install import digest_file, verify
from edge_publish import (
    check_crsf,
    check_gnss,
    check_history,
    check_integrated_bench,
    check_mavlink,
    check_remoteid,
)

ARCHES = {"arm64": "aarch64", "amd64": "x86_64"}
API = f"repos/{REPO}/"
WEB = f"https://github.com/{REPO}"
WORKFLOW_NAME = "Standalone Linux edge runtime"


def git(*args):
    return subprocess.check_output(["git", *args], timeout=30).decode().strip()


def api(path, data=None, method="GET", dest=None):
    """Never retry mutations blindly. A later run reconciles the server state."""
    cmd = ["gh", "api", API + path, "--method", method]
    if data is not None:
        cmd += ["--input", "-"]
    for attempt in range(3):
        try:
            if dest:
                with dest.open("wb") as f:
                    subprocess.run(cmd, stdout=f, stderr=subprocess.PIPE, timeout=100, check=True)
                return None
            return json.loads(
                subprocess.check_output(
                    cmd,
                    input=json.dumps(data).encode() if data is not None else None,
                    stderr=subprocess.PIPE,
                    timeout=40,
                )
            )
        except (subprocess.SubprocessError, json.JSONDecodeError):
            if method != "GET" or attempt == 2:
                raise RuntimeError(
                    f"GitHub {method} failed for {path.split('?')[0]}. Check permissions, run and artifact expiry."
                ) from None
            time.sleep(2**attempt)
    raise RuntimeError("GitHub unavailable")


def validate_tag(tag, v):
    version(v)
    require(
        re.fullmatch(r"v" + re.escape(v) + r"-preview\.[1-9][0-9]{0,8}", tag),
        "expected vVERSION-preview.N",
    )


def check_run(run, sha, run_id):
    require(
        run["id"] == int(run_id)
        and run["head_sha"] == sha
        and run["head_branch"] == "main"
        and run["path"] == WORKFLOW
        and run["name"] == WORKFLOW_NAME
        and run["event"] in ("push", "workflow_dispatch")
        and run["repository"]["full_name"] == run["head_repository"]["full_name"] == REPO
        and run["status"] == "completed"
        and run["conclusion"] == "success"
        and type(run["run_attempt"]) is int
        and run["run_attempt"] > 0,
        "expected successful native main run from this repository and exact commit",
    )


def select(sha, run_id):
    if not run_id:
        rows = api(
            f"actions/workflows/phase-06-edge.yml/runs?branch=main&head_sha={sha}&status=success&per_page=100"
        )["workflow_runs"]
        ids = [
            r["id"]
            for r in rows
            if r["event"] in ("push", "workflow_dispatch")
            and r["head_sha"] == sha
            and r["head_branch"] == "main"
        ]
        require(
            ids,
            "No successful native main build for this commit. Run phase-06-edge.yml on main first.",
        )
        run_id = str(max(ids))
    require(re.fullmatch("[1-9][0-9]{0,19}", run_id), "invalid run_id")
    run = api("actions/runs/" + run_id)
    check_run(run, sha, run_id)
    return run


def unpack(archive, folder):
    folder.mkdir()
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        require(
            0 < len(entries) <= 1024 and sum(x.file_size for x in entries) <= BUDGET,
            "ZIP budget exceeded",
        )
        for item in entries:
            name = item.filename.removesuffix("/")
            require(
                re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", name)
                and not set(name.split("/")) & {".", ".."}
                and stat.S_IFMT(item.external_attr >> 16)
                in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG)
                and not item.flag_bits & 1
                and item.file_size <= MAX,
                "unsafe ZIP member",
            )
            if not item.is_dir():
                path = folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as src, path.open("xb") as out:
                    shutil.copyfileobj(src, out, 262144)


def sums(folder):
    return "".join(
        f"{digest_file(p)}  {p.relative_to(folder)}\n"
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p != folder / "SHA256SUMS"
    )


def check_files(folder, names):
    actual = {str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()}
    require(
        actual == names | {"SHA256SUMS"} and (folder / "SHA256SUMS").read_text() == sums(folder),
        "unexpected file set or SHA256SUMS mismatch",
    )


def collect(work, out, run, tag, v, lock):
    sha = run["head_sha"]
    rid = run["id"]
    suffix = f"{sha}-{rid}.{run['run_attempt']}"
    build = f"gha-{rid}.{run['run_attempt']}"
    artifacts = api(f"actions/runs/{rid}/artifacts?per_page=100")["artifacts"]

    def fetch(name, path):
        matches = [a for a in artifacts if a["name"] == name]
        require(
            len(matches) == 1 and not matches[0]["expired"],
            f"{name} missing or expired. Rebuild both architectures.",
        )
        art = matches[0]
        require(
            0 < art["size_in_bytes"] <= MAX
            and art["workflow_run"]["id"] == rid
            and art["workflow_run"]["head_sha"] == sha,
            "artifact origin or size mismatch",
        )
        api(f"actions/artifacts/{int(art['id'])}/zip", dest=path)
        require(
            path.stat().st_size == art["size_in_bytes"]
            and art["digest"] == "sha256:" + digest_file(path),
            "artifact SHA256 mismatch",
        )

    candidate = work / "candidate"
    fetch("release-candidate-" + suffix, work / "input.zip")
    unpack(work / "input.zip", candidate)
    index = candidate / "release-index.json"
    doc = json.loads(index.read_bytes())
    require(
        doc["schema"] == 1
        and doc["repository"] == REPO
        and doc["workflow"] == WORKFLOW
        and doc["channel"] == "candidate"
        and doc["version"] == v
        and doc["tag"] == "v" + v
        and doc["commit"] == sha
        and doc["build_id"] == build
        and set(doc["assets"]) == set(ARCHES),
        "candidate identity mismatch",
    )
    names = {"NOTES.md"}
    archives = set()
    for arch in ARCHES:
        stem = f"ofn-edge-{v}-{arch}"
        names.update({stem + ".release.json", stem + ".cdx.json", arch + "-trial.json"})
        archives.add(stem + ".zip")
    check_files(candidate, names | archives | {"release-index.json", "stable-index.json"})
    require(
        doc["metadata"] == {n: digest_file(candidate / n) for n in names},
        "candidate metadata mismatch",
    )
    for file in names | {"release-index.json"}:
        shutil.copyfile(candidate / file, out / file)
    for arch, cpu in ARCHES.items():
        stem = f"ofn-edge-{v}-{arch}"
        row = doc["assets"][arch]
        payload = candidate / (stem + ".zip")
        require(
            row["file"] == payload.name
            and row["sha256"] == digest_file(payload)
            and row["bytes"] == payload.stat().st_size,
            "payload mismatch",
        )
        root = work / arch
        unpack(payload, root)
        d = verify(root)
        require(
            d["schema"] == 3
            and d["architecture"] == cpu
            and d["git_commit"] == sha
            and d["build_id"] == build
            and d["release_version"] == v
            and d["dependency_lock_sha256"] == lock
            and digest_file(root / "release.json")
            == row["manifest_sha256"]
            == digest_file(out / (stem + ".release.json")),
            "inconsistent release metadata",
        )
        trial = json.loads((out / (arch + "-trial.json")).read_bytes())
        if "development_phase" in d:
            check_gnss(d, trial, arch, row["manifest_sha256"])
            check_crsf(d, trial, arch, row["manifest_sha256"])
            check_mavlink(d, trial, arch, row["manifest_sha256"])
            check_history(d, trial, arch, row["manifest_sha256"])
            check_remoteid(d, trial, arch, row["manifest_sha256"])
            check_integrated_bench(d, trial, arch, row["manifest_sha256"])
        for key in ("development_phase", "feature_manifest"):
            value = d.get(key, "UNKNOWN")
            require(doc.setdefault(key, value) == value, "inconsistent native capabilities")
        require(
            trial["arch"] == arch
            and trial["build"] == build
            and trial["commit"] == sha
            and trial["runs"]
            and all(t["states"][-1]["state"] == "COMPLETED" for t in trial["runs"]),
            "missing upgrade evidence",
        )
        zip_path = out / f"ofn-install-{tag[1:]}-{arch}.zip"
        fetch(f"ofn-install-{v}-{arch}-{suffix}", zip_path)
        kit = work / ("kit-" + arch)
        unpack(zip_path, kit)
        expected = {
            n: h
            for n, h in d["files"].items()
            if n == "install.sh" or n.startswith(("scripts/", "docs/", "configs/", "deployments/"))
        }
        expected.update({payload.name: row["sha256"], index.name: digest_file(index)})
        check_files(kit, set(expected))
        require(
            "install.sh" in expected
            and all(digest_file(kit / n) == h for n, h in expected.items()),
            "deployment differs from verified bundle",
        )
    return doc


def describe(out, doc, run, tag, changes, phase):
    sha = doc["commit"]
    url = f"{WEB}/actions/runs/{run['id']}"
    pin = digest_file(out / "release-index.json")
    features = doc.get("feature_manifest")
    crsf = (
        "INCLUDED · installed PTY, recovery and upgrade/rollback PASS"
        if isinstance(features, dict) and features.get("crsf_passive") == "INCLUDED"
        else "UNKNOWN"
    )
    mavlink = (
        "INCLUDED"
        if isinstance(features, dict) and features.get("mavlink_passive") == "INCLUDED"
        else "UNKNOWN"
    )
    notes = f"""# OpenFieldNet {tag} · Developer Preview / 开发预览
Base / 基础版本 {doc["version"]} · {phase} · {doc["build_id"]}
Technical stage {doc["version"][2:]} · Built {doc["created"]} · GNSS {("INCLUDED · NMEA/UBX, PTY raw, SIGKILL, upgrade/rollback PASS" if doc.get("feature_manifest", "UNKNOWN") != "UNKNOWN" else "UNKNOWN")} · Physical serial and power loss NOT_RUN
CRSF {crsf} · standalone MAVLink {mavlink}
[Commit]({WEB}/commit/{sha}) · [Native CI / 原生测试]({url})
ARM64 + AMD64 Linux offline installation and rollback / 离线安装及回滚 PASS
Raspberry Pi hardware / 树莓派实机 NOT_RUN · UNSIGNED · Pre-release only / 仅限预览

## Changes, features and fixes / 变更、新增与修复
{changes}

[Changelog / 变更日志]({WEB}/blob/{sha}/CHANGELOG.md) · [Reviews / 阶段评审]({WEB}/tree/{sha}/docs/reviews) · [Limitations / 已知限制]({WEB}/blob/{sha}/KNOWN_ISSUES.md)

## Install or upgrade / 安装或升级
Download one ofn-install ZIP for your architecture. Verify SHA256SUMS and the independent build summary before running bash install.sh. Choose 2 to install or 3 to upgrade. Never interrupt an active experiment.
仅下载对应架构的 ofn-install ZIP，核对外层摘要和独立构建摘要。解压后运行 bash install.sh，首次选 2，升级选 3。先停止相关实验并备份。此版本未经正式签名，不适用于 Stable 自动更新。
[Guide / 手册]({WEB}/blob/{sha}/docs/deployment/edge-install-quickstart.zh-CN.md)

Candidate index SHA-256 / 候选索引摘要 `{pin}`
"""
    (out / "RELEASE_NOTES.md").write_text(notes)
    manifest = {
        "schema": 1,
        "project": "OpenFieldNet",
        "base_version": doc["version"],
        "release_tag": tag,
        "channel": "preview",
        "phase": phase,
        "development_phase": doc.get("development_phase", "UNKNOWN"),
        "feature_manifest": doc.get("feature_manifest", "UNKNOWN"),
        "stage": doc["version"][2:],
        "commit": sha,
        "run_id": run["id"],
        "run_attempt": run["run_attempt"],
        "build_id": doc["build_id"],
        "built_at": doc["created"],
        "native_run_updated_at": run["updated_at"],
        "published_at": None,
        "publication_time_source": f"https://api.github.com/{API}releases/tags/{tag}#published_at",
        "architectures": list(ARCHES),
        "signature": "UNSIGNED",
        "native_ci": "PASS",
        "hardware": "NOT_RUN",
        "files": {
            p.name: {"bytes": p.stat().st_size, "sha256": digest_file(p)}
            for p in sorted(out.iterdir())
        },
    }
    (out / "release-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (out / "SHA256SUMS").write_text(sums(out))
    return notes


def upload(release_id, path):
    import http.client

    conn = http.client.HTTPSConnection("uploads.github.com", timeout=120)
    try:
        with path.open("rb") as f:
            conn.request(
                "POST",
                f"/{API}releases/{int(release_id)}/assets?name={path.name}",
                body=f,
                headers={
                    "Authorization": "Bearer " + os.environ["GH_TOKEN"],
                    "Content-Length": str(path.stat().st_size),
                    "Content-Type": "application/octet-stream",
                    "User-Agent": "OpenFieldNet-preview",
                },
            )
            response = conn.getresponse()
            require(
                response.status == 201,
                "upload failed. Draft retained, rerun with identical inputs.",
            )
    finally:
        conn.close()


def lookup(tag):
    found = []
    for page in range(1, 21):
        releases = api(f"releases?per_page=100&page={page}")
        found.extend(r for r in releases if r["tag_name"] == tag)
        if len(releases) < 100:
            break
    else:
        raise ValueError("too many releases to safely check")
    require(len(found) <= 1, "duplicate release records")
    return found[0] if found else None


def check_assets(out, release, complete):
    files = {p.name: p for p in out.iterdir()}
    for a in release["assets"]:
        f = files.pop(a["name"], None)
        require(
            f
            and a["state"] == "uploaded"
            and a["size"] == f.stat().st_size
            and a["digest"] == "sha256:" + digest_file(f),
            "unexpected or inconsistent remote asset",
        )
    require(not complete or not files, "missing uploaded assets")
    return list(files.values())


def ref(tag, sha):
    matches = api("git/matching-refs/tags/" + tag)
    exists = any(m["ref"] == "refs/tags/" + tag for m in matches)
    if exists:
        require(api("commits/" + tag)["sha"] == sha, "existing tag points elsewhere")
    return exists


def promote(out, tag, sha, notes, mode):
    title = f"OpenFieldNet {tag} – Developer Preview"
    expected = {
        "target_commitish": sha,
        "tag_name": tag,
        "name": title,
        "draft": True,
        "prerelease": True,
        "body": notes,
    }

    def consistent(r):
        require(r["draft"], "public release is immutable")
        require(all(r[k] == v for k, v in expected.items()), "draft mismatch, review manually")

    ref(tag, sha)
    release = lookup(tag)
    if release:
        consistent(release)
        check_assets(out, release, False)
    if mode == "dry-run":
        print("DRY_RUN verified", tag, sha, digest_file(out / "release-manifest.json"))
        return
    if not release:
        release = api("releases", expected | {"make_latest": "false"}, "POST")
    consistent(release)
    rid = int(release["id"])
    route = f"releases/{rid}"
    for path in check_assets(out, release, False):
        consistent(api(route))
        upload(rid, path)
    release = api(route)
    consistent(release)
    check_assets(out, release, True)
    if mode == "publish":
        if not ref(tag, sha):
            api("git/refs", {"ref": "refs/tags/" + tag, "sha": sha}, "POST")
        require(ref(tag, sha), "tag unavailable")
        latest = api(route)
        consistent(latest)
        check_assets(out, latest, True)
        release = api(route, {"draft": False, "prerelease": True, "make_latest": "false"}, "PATCH")
        require(not release["draft"] and release["prerelease"], "unexpected release state")
    print(release["html_url"])
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as f:
            print(
                f"Release {tag} · published_at = {release.get('published_at') or 'DRAFT'}", file=f
            )
            print(f"\n[Release]({release['html_url']})", file=f)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--run-id", default="")
    parser.add_argument("--commit", default="origin/main")
    parser.add_argument("--mode", choices=["dry-run", "draft", "publish"], default="dry-run")
    args = parser.parse_args()
    require(
        args.commit == "origin/main" or re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", args.commit),
        "invalid commit",
    )
    sha = git("rev-parse", args.commit + "^{commit}")
    git("merge-base", "--is-ancestor", sha, "origin/main")
    v = git("show", sha + ":VERSION")
    validate_tag(args.tag, v)
    require(
        tomllib.loads(git("show", sha + ":packages/edge/pyproject.toml"))["project"]["version"]
        == v,
        "Edge version drift",
    )
    lock = hashlib.sha256(subprocess.check_output(["git", "show", sha + ":uv.lock"])).hexdigest()
    run = select(sha, args.run_id)
    print(f"Selected {WEB}/actions/runs/{run['id']}, attempt {run['run_attempt']}", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        out = work / "preview"
        out.mkdir()
        doc = collect(work, out, run, args.tag, v, lock)
        changes = git("show", sha + ":CHANGELOG.md").split("## ")[1][:1200]
        phase = doc["development_phase"]
        if phase != "UNKNOWN":
            require(git("show", sha + ":DEVELOPMENT_PHASE") == phase, "development phase mismatch")
        if args.mode != "dry-run":
            require(
                phase != "UNKNOWN"
                and os.environ.get("EXPECTED_ATTEMPT") == str(run["run_attempt"])
                and bool(os.environ.get("EXPECTED_MANIFEST")),
                "native validation missing or stale",
            )
        previous = git(
            "tag", "--merged", sha, "--sort=-version:refname", "--list", f"v{v}-preview.*"
        )
        prior = next(
            (
                t
                for t in previous.splitlines()
                if re.fullmatch(r"v[0-9.]+-preview\.[1-9][0-9]{0,8}", t)
                and int(t.rsplit(".", 1)[1]) < int(args.tag.rsplit(".", 1)[1])
            ),
            None,
        )
        if prior:
            changes_since = git("log", "-24", "--format=- %h %s", prior + ".." + sha)
            history = f"Since / 相对 {prior}\n\n" + (
                changes_since or "Same source commit / 源码提交相同"
            )
        else:
            history = git("log", "-12", "--format=- %h %s", sha)
        history = history.replace("@", "＠")
        notes = describe(out, doc, run, args.tag, changes + "\n\n" + history, "Phase " + phase)
        if os.environ.get("EXPECTED_MANIFEST"):
            require(
                digest_file(out / "release-manifest.json") == os.environ["EXPECTED_MANIFEST"],
                "build changed since validation",
            )
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
                print(
                    f"## {args.tag} · {args.mode} · UNSIGNED\n\nCommit {sha} · {doc['build_id']} · Hardware NOT_RUN\n\n```",
                    file=summary,
                )
                print((out / "SHA256SUMS").read_text() + "```", file=summary)
        promote(out, args.tag, sha, notes, args.mode)
        if args.mode == "dry-run" and os.environ.get("GITHUB_OUTPUT"):
            with Path(os.environ["GITHUB_OUTPUT"]).open("a") as f:
                print(f"run={int(run['id'])}", file=f)
                print(f"attempt={int(run['run_attempt'])}", file=f)
                print(f"manifest={digest_file(out / 'release-manifest.json')}", file=f)


if __name__ == "__main__":
    main()
