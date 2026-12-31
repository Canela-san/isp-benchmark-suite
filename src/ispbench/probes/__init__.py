"""Probes: one packet or one connection, and what came back (docs/plano/03-metodologia.md, 3.4).

All of them are implemented here, without calling ``ping`` or ``mtr`` and reading their text, so
Linux and Windows give the same kind of result.
"""

from __future__ import annotations

import sys

from ispbench.i18n import tr
from ispbench.probes.base import (
    TIMED_OUT,
    TIMEOUT_S,
    IcmpBackend,
    IcmpUnavailableError,
    ProbeResult,
    ReplyKind,
)

__all__ = [
    "TIMED_OUT",
    "TIMEOUT_S",
    "IcmpBackend",
    "IcmpUnavailableError",
    "ProbeResult",
    "ReplyKind",
    "system_icmp",
]


if sys.platform == "win32":

    def system_icmp() -> IcmpBackend:
        """The ICMP backend of this system. Raises ``IcmpUnavailableError`` when ping is not
        allowed."""
        from ispbench.probes.icmp_windows import WindowsIcmp

        return WindowsIcmp()

elif sys.platform == "linux":

    def system_icmp() -> IcmpBackend:
        """The ICMP backend of this system. Raises ``IcmpUnavailableError`` when ping is not
        allowed."""
        from ispbench.probes.icmp_linux import LinuxIcmp

        return LinuxIcmp()

else:

    def system_icmp() -> IcmpBackend:
        raise IcmpUnavailableError(
            tr("sistema não suportado: {platform}").format(platform=sys.platform)
        )
