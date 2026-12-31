"""Telling the person something, best effort: a measurement never fails because of a notice.

Linux asks the desktop directly over D-Bus (``busctl`` comes with systemd, which the campaigns
already need). Windows shows a toast through PowerShell, under the app's Start menu entry.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from xml.sax.saxutils import escape

from ispbench import APP_ID, APP_NAME

WINDOWS_APP_ID = "Canela-san.ISPBench"
"""The AppUserModelID of the Start menu shortcut (packaging/windows/ispbench.iss)."""


def linux_command(title: str, text: str) -> list[str]:
    return [
        "busctl", "--user", "call",
        "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
        "org.freedesktop.Notifications", "Notify", "susssasa{sv}i",
        # app, replaces, icon, title, body, no actions, one hint (whose icon it is), default time
        APP_NAME, "0", APP_ID, title, escape(text), "0", "1", "desktop-entry", "s", APP_ID, "--",
        "-1",
    ]  # fmt: skip


def windows_command(title: str, text: str) -> list[str]:
    toast = (
        f"<toast><visual><binding template='ToastGeneric'><text>{escape(title)}</text>"
        f"<text>{escape(text)}</text></binding></visual></toast>"
    )
    kinds = "Windows.UI.Notifications", "Windows.Data.Xml.Dom.XmlDocument"
    script = ";".join(
        [
            f"[void][{kinds[0]}.ToastNotificationManager,{kinds[0]},ContentType=WindowsRuntime]",
            f"[void][{kinds[1]},{kinds[1]},ContentType=WindowsRuntime]",
            f"$x=New-Object {kinds[1]}",
            "$x.LoadXml($env:ISPBENCH_TOAST)",
            f"$t=New-Object {kinds[0]}.ToastNotification $x",
            f"[{kinds[0]}.ToastNotificationManager]::CreateToastNotifier('{WINDOWS_APP_ID}').Show($t)",
        ]
    )
    # The text goes in the environment, never in the script: a scenario title is not code.
    os.environ["ISPBENCH_TOAST"] = toast
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]


def tell(title: str, text: str) -> bool:
    """On this computer and, for who asked for it, on the phone."""
    from ispbench import config, phone

    shown = notify(title, text)
    settings = config.load()
    if not phone.is_on(settings) or os.environ.get("ISPBENCH_NO_NOTIFICATIONS"):
        return shown
    return phone.send(settings, title, text) or shown


def notify(title: str, text: str) -> bool:
    if os.environ.get("ISPBENCH_NO_NOTIFICATIONS"):
        return False
    argv = windows_command(title, text) if os.name == "nt" else linux_command(title, text)
    if shutil.which(argv[0]) is None:
        return False
    try:
        done = subprocess.run(  # noqa: S603 - fixed programs, the text as data
            argv,
            capture_output=True,
            timeout=20,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError, subprocess.TimeoutExpired:
        return False
    return done.returncode == 0
