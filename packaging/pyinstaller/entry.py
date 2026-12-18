"""Entry point of the packaged app. One bundle, two executables sharing it:

- ``ispbench`` (console): the command line, also used by the scheduler and by the app to measure;
- ``ispbench-gui`` (windowed on Windows): the desktop app.

The executable's own name says which one runs.
"""

import sys
from pathlib import Path

for _name in ("stdout", "stderr"):
    _stream = getattr(sys, _name)
    if _stream is None:
        # A windowed Windows executable has no output unless someone redirects it.
        setattr(sys, _name, Path(__import__("os").devnull).open("w", encoding="utf-8"))  # noqa: SIM115
    elif (_stream.encoding or "").lower().replace("-", "") != "utf8":
        # Windows pipes default to the ANSI code page, which cannot write ✓ or accented paths.
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")

if Path(sys.executable).stem.lower().endswith("-gui"):
    from ispbench.gui.app import main
else:
    from ispbench.cli import main

raise SystemExit(main())
