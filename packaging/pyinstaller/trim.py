"""What PyInstaller collects and the app does not use, removed at build time.

Nothing the app does depends on what leaves here, and :func:`check_dependencies` refuses a build
where a library that stays needs one that left (a Qt plugin would otherwise stop loading silently).

- Platforms without a window system (framebuffer, VNC, EGLFS) and their device integrations.
- Qt's network stack (the app's network is Python's), its TLS plugins, Kerberos and OpenSSL.
- The GTK 3 platform theme, which drags the build machine's GTK, Pango and Cairo into the
  package; mixed with the user's own GTK they break themes. The app draws its own style (Fusion).
- Image formats the app never reads (it only uses SVG and PNG) and Qt's own translations.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

Entry = tuple[str, str, str]  # (path inside the package, source path, kind)

LEAVE_OUT = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"platforms[/\\](lib)?q(eglfs|linuxfb|vnc|vkkhrdisplay|minimalegl)\.[^/\\]*$",
        r"(^|[/\\])egldeviceintegrations[/\\]",
        r"(^|[/\\])(lib)?qt6eglfs[^/\\]*$",
        r"(^|[/\\])pyside6[/\\](qt[/\\])?translations[/\\]",
        r"(^|[/\\])(lib)?qt6network[^/\\]*$",
        r"(^|[/\\])qtnetwork\.[^/\\]*$",
        r"[/\\]plugins[/\\](tls|networkinformation)[/\\]",
        r"generic[/\\](lib)?qtuiotouchplugin\.[^/\\]*$",
        r"^lib(gssapi_krb5|krb5|k5crypto|com_err|krb5support|keyutils|ssl|crypto)\.so[^/]*$",
        r"platformthemes[/\\]libqgtk3\.so$",
        r"^lib(gtk-3|gdk-3|atk-1\.0|atk-bridge-2\.0|atspi|cairo|cairo-gobject|pango-1\.0|pangocairo-1\.0"
        r"|pangoft2-1\.0|gdk_pixbuf-2\.0|epoxy|pixman-1|fribidi|thai|datrie|Xcomposite|Xcursor|Xdamage"
        r"|Xinerama|Xi|Xrandr)\.so[^/]*$",
        r"imageformats[/\\](lib)?q(gif|icns|jpeg|tga|tiff|wbmp|webp|pdf)\.[^/\\]*$",
        r"^lib(jpeg|tiff|webp|webpdemux|webpmux|sharpyuv)\.so[^/]*$",
    )
)


def left_out(destination: str) -> bool:
    return any(rule.search(destination) for rule in LEAVE_OUT)


def split(entries: Iterable[Entry]) -> tuple[list[Entry], list[Entry]]:
    kept: list[Entry] = []
    removed: list[Entry] = []
    for entry in entries:
        (removed if left_out(entry[0]) else kept).append(entry)
    return kept, removed


def needed(library: Path) -> set[str]:
    """The DT_NEEDED names of an ELF file (empty outside Linux or without readelf)."""
    if sys.platform != "linux" or not shutil.which("readelf"):
        return set()
    output = subprocess.run(
        ["readelf", "-d", str(library)], capture_output=True, text=True, check=False
    ).stdout
    return set(re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", output))


def check_dependencies(kept: Iterable[Entry], removed: Iterable[Entry]) -> None:
    """Stop the build when a library that stays needs one that was removed."""
    gone = {Path(destination).name for destination, *_ in removed}
    missing = [
        f"{destination} needs {', '.join(sorted(wanted))}"
        for destination, source, kind in kept
        if kind in ("BINARY", "EXTENSION") and (wanted := needed(Path(source)) & gone)
    ]
    if missing:
        raise SystemExit(
            "trim.py removed libraries that are still needed:\n  " + "\n  ".join(missing)
        )
