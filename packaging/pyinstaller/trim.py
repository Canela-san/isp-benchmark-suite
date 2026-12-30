"""What PyInstaller collects and the package should not carry, removed at build time.

**Unused** (:data:`LEAVE_OUT`). Nothing the app does depends on it, and :func:`check_dependencies`
refuses a build where a library that stays needs one that left (a Qt plugin would otherwise stop
loading silently):

- Platforms without a window system (framebuffer, VNC, EGLFS) and their device integrations.
- Qt's network stack (the app's network is Python's), its TLS plugins, Kerberos and OpenSSL.
- The GTK 3 platform theme, which drags the build machine's GTK, Pango and Cairo into the
  package; mixed with the user's own GTK they break themes. The app draws its own style (Fusion).
- Image formats the app never reads. SVG and ICO are its own; PNG, JPG, WebP and BMP are for the
  picture under a floor plan (``KINDS`` in ``gui/plan/picture.py``).
- Qt's own translations, but the Portuguese one of its base texts (the copy and paste menus, its
  file window).

**From the system**, on Linux (:data:`FROM_THE_SYSTEM`). The package is built on the oldest
distribution it serves, so every target has these libraries at the same version or newer. They
must come from the system because they work in pairs with libraries that always do: the bundled
``libxkbcommon`` of Ubuntu 22.04 next to the system's ``libxkbcommon-x11`` crashed the app on exit
on Ubuntu 26.04; ``libgbm`` goes with the Mesa drivers, ``libstdc++`` with the LLVM inside Mesa,
fontconfig with the system's font configuration. ``packaging/linux/deb.py`` declares them, and
:func:`without_orphans` then drops what only they needed (HarfBuzz, PNG, compression libraries).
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
        r"(^|[/\\])pyside6[/\\](qt[/\\])?translations[/\\](?!qtbase_pt_BR\.qm$)",
        r"(^|[/\\])(lib)?qt6network[^/\\]*$",
        r"(^|[/\\])qtnetwork\.[^/\\]*$",
        r"[/\\]plugins[/\\](tls|networkinformation)[/\\]",
        r"generic[/\\](lib)?qtuiotouchplugin\.[^/\\]*$",
        r"^lib(gssapi_krb5|krb5|k5crypto|com_err|krb5support|keyutils|ssl|crypto)\.so[^/]*$",
        r"platformthemes[/\\]libqgtk3\.so$",
        r"^lib(gtk-3|gdk-3|atk-1\.0|atk-bridge-2\.0|atspi|cairo|cairo-gobject|pango-1\.0|pangocairo-1\.0"
        r"|pangoft2-1\.0|gdk_pixbuf-2\.0|epoxy|pixman-1|fribidi|thai|datrie|Xcomposite|Xcursor|Xdamage"
        r"|Xinerama|Xi|Xrandr)\.so[^/]*$",
        r"imageformats[/\\](lib)?q(gif|icns|tga|tiff|wbmp|pdf)\.[^/\\]*$",
        r"^lib(jpeg|tiff|webp|webpdemux|webpmux|sharpyuv)\.so[^/]*$",
    )
)


FROM_THE_SYSTEM = re.compile(
    r"""^lib(
        stdc\+\+ | gcc_s
        | X11 | X11-xcb | Xau | Xdmcp | Xext | Xfixes | Xrender
        | xcb(-[a-z0-9-]+)? | xkbcommon(-x11)?
        | wayland-[a-z]+ | gbm | drm
        | fontconfig | freetype
        | (glib | gobject | gio | gmodule | gthread)-2\.0 | dbus-1
    )\.so(\.[0-9]+)*$""",
    re.VERBOSE,
)
SYSTEM_DIRS = ("/lib/", "/lib64/", "/usr/lib/", "/usr/lib64/")


def left_out(destination: str) -> bool:
    return any(rule.search(destination) for rule in LEAVE_OUT)


def from_the_system(destination: str) -> bool:
    return sys.platform == "linux" and bool(FROM_THE_SYSTEM.match(Path(destination).name))


def split(entries: Iterable[Entry]) -> tuple[list[Entry], list[Entry]]:
    kept: list[Entry] = []
    removed: list[Entry] = []
    for entry in entries:
        (removed if left_out(entry[0]) else kept).append(entry)
    return kept, removed


def system_provided(entries: Iterable[Entry]) -> tuple[list[Entry], list[Entry]]:
    kept: list[Entry] = []
    removed: list[Entry] = []
    for entry in entries:
        (removed if from_the_system(entry[0]) else kept).append(entry)
    return kept, removed


def without_orphans(entries: list[Entry]) -> list[Entry]:
    """Drop the build machine's libraries that nothing in the package needs any more (on Linux)."""
    if sys.platform != "linux":
        return entries
    kept = list(entries)
    while True:
        wanted = set().union(
            *(needed(Path(source)) for _, source, kind in kept if kind in ("BINARY", "EXTENSION"))
        )
        orphans = [
            e
            for e in kept
            if e[2] == "BINARY"
            and e[1].startswith(SYSTEM_DIRS)
            and "/" not in e[0]
            and Path(e[0]).name not in wanted
        ]
        if not orphans:
            return kept
        kept = [e for e in kept if e not in orphans]


def needed(library: Path) -> set[str]:
    """The DT_NEEDED names of an ELF file (empty outside Linux)."""
    if sys.platform != "linux":
        return set()
    if not shutil.which("readelf"):  # without it, every library would look unneeded
        raise SystemExit("trim.py needs readelf (package binutils)")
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
