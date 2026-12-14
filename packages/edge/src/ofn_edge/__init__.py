"""Shared offline runtime for OpenFieldNet edge processes."""

from importlib.metadata import PackageNotFoundError, version


def package_version() -> str:
    try:
        return version("ofn-edge")
    except PackageNotFoundError:
        return "UNKNOWN"
