"""Stable, per-user deployment bindings. No node or version interpolation."""

import fcntl
import json
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path


def xdg(kind):
    value = Path(os.environ.get("XDG_" + kind + "_HOME", ""))
    return (
        value
        if value.is_absolute()
        else Path.home()
        / {"CONFIG": ".config", "STATE": ".local/state", "DATA": ".local/share"}[kind]
    )


def unit_dir():
    return xdg("CONFIG") / "systemd/user"


def defaults(instance=None):
    if instance is not None and not re.fullmatch("[a-z][a-z0-9-]{0,39}", instance):
        raise ValueError("invalid instance name")
    suffix = "-" + instance if instance else ""
    name = "openfieldnet-edge" + suffix
    tool = "ofn-edge" + suffix
    return (
        xdg("DATA") / name,
        xdg("CONFIG") / "openfieldnet" / ("edge" + suffix + ".toml"),
        xdg("STATE") / name,
        unit_dir() / (tool + ".service"),
        Path.home() / ".local/bin" / tool,
    )


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(json.dumps(data, sort_keys=True).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def lock(path, shared=False):
    if path.is_symlink():
        raise ValueError("unsafe lock")
    with path.open("a") as f:
        try:
            fcntl.flock(f, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("maintenance or acceptance already active") from exc
        yield f


def check_link(link, prefix):
    if link.parent.resolve() != link.parent:
        raise ValueError("unsafe CLI parent")
    if link.is_symlink():
        if link.readlink() != prefix / "current/bin/ofn-edge":
            raise ValueError(f"CLI conflict at {link}")
    elif link.exists():
        raise ValueError(f"will not overwrite existing CLI at {link}")


def bind(p, c, unit, link):
    check_link(link, p)
    link.parent.mkdir(parents=True, exist_ok=True)
    if not link.is_symlink():
        link.symlink_to(p / "current/bin/ofn-edge")
    atomic(p / "maintenance/layout.json", {"config": str(c), "unit": str(unit), "cli": str(link)})


def paths(a):
    p, c, state, unit, link = defaults(a.instance)
    p = (a.prefix or p).absolute()
    if p.resolve() != p:
        raise ValueError("unsafe prefix")
    file = p / "maintenance/layout.json"
    if file.is_file():
        if file.resolve() != file:
            raise ValueError("unsafe binding")
        binding = json.loads(file.read_text())
        c, unit, link = (Path(binding[k]) for k in ("config", "unit", "cli"))
        if (a.unit and a.unit != unit) or (a.config and a.config.absolute() != c):
            raise ValueError("conflicting instance binding")
        if link.parent != Path.home() / ".local/bin" or not re.fullmatch(
            "ofn-edge(-[a-z][a-z0-9-]{0,39})?", link.name
        ):
            raise ValueError("invalid CLI binding")
    return p, (a.config or c).absolute(), (a.state_dir or state).absolute(), a.unit or unit, link
