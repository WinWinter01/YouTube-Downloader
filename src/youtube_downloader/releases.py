"""Stable GitHub releases for Android."""
import re

import requests

REPO = "WinWinter01/YouTube-Downloader"
PAGE = f"https://github.com/{REPO}/releases/latest"


def version(value):
    if isinstance(value, str) and re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", value):
        return tuple(map(int, value.removeprefix("v").split(".")))


def newer_release(installed):
    current = version(installed)
    if current is None:
        return None
    response = requests.get(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=5)
    response.raise_for_status()
    release = response.json()
    tag = release.get("tag_name")
    latest = version(tag)
    if latest and latest > current and not release.get("prerelease") and not release.get("draft"):
        return tag
