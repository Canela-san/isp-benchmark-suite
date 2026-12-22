"""The arithmetic everybody gets wrong once: bits and bytes."""

from __future__ import annotations

HEADERS = 0.94
"""What is left for the file after the headers of every packet."""


def megabytes_per_second(mbps: float) -> float:
    """``500 Mbps`` is ``62.5 MB/s``: what a download window shows."""
    return mbps / 8


def download_seconds(gigabytes: float, mbps: float) -> float | None:
    """How long a file takes at a speed, with the headers in the account."""
    if gigabytes <= 0 or mbps <= 0:
        return None
    return gigabytes * 8000 / (mbps * HEADERS)
