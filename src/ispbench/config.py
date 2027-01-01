"""``config.toml``: the person's choices (docs/plano/05-arquitetura.md, 5.6).

Readable and editable by hand; the app's settings screen writes it. Unknown keys are kept as they
are, missing ones take the defaults below.
"""

from __future__ import annotations

import json
import math
import re
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ispbench import paths

PROVIDERS = ("cloudflare", "ndt7", "none")
THEMES = ("system", "light", "dark", "black", "contrast_light", "contrast_dark")
SIZES = (90, 100, 115, 130, 150)
"""Of everything on the screen, in percent."""
MENUS = ("wide", "narrow")
NTFY = "https://ntfy.sh"
PROFILES = ("quick", "standard")
MEDIA = ("ethernet", "wifi")
NOTIFY = ("problems", "all", "none")
QUIET_DAYS = ("none", "weekdays", "every")
WATCH_NOTIFY = ("each", "daily", "none")
BATTERY = ("normal", "latency", "wait")
WHEELS = ("auto", "zoom", "pan")
BY_HAND = "manual"
"""A pause without an end: it lasts until the person resumes."""
_CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


@dataclass(frozen=True, slots=True)
class Config:
    language: str = "pt_BR"
    theme: str = "system"
    size: int = 100
    """How big everything is, on top of what the system already asks for."""
    menu: str = "wide"
    """The menu with words, or ``narrow``, only with its pictures."""
    window: str = ""
    """How the window was when it was closed: ``1240x820``, or ``max``."""
    home_hidden: tuple[str, ...] = ()
    """The parts of the home screen the person does not want there."""
    tray: bool = False
    """An icon near the clock, where the app stays when its window is closed."""
    phone: bool = False
    """The notices also go to the phone (``ispbench.phone``), under ``phone_topic``."""
    phone_topic: str = ""
    phone_server: str = NTFY
    updates: str = ""
    """Whether to look for a newer version: ``yes``, ``no``, or nothing while it was not asked."""
    updates_at: str = ""
    updates_found: str = ""
    updates_off: str = ""
    """The version the person does not want to hear about again."""
    news_seen: str = ""
    """The version whose news the person already saw."""
    seen_at: str = ""
    """When the person was last in front of the app, to tell what happened since."""
    cleanup_since: str = ""
    """Measurements up to here were looked at, and stay as they are."""
    provider: str = "cloudflare"
    ndt7_consent: bool = False
    """M-Lab publishes each NDT7 result with the IP address of whoever ran it."""
    trim_route_hops: int = 2
    """Public hops removed from routes in exports: the first ones can point to the region."""
    onboarded: bool = False
    """The app's first-run assistant was finished (or skipped)."""
    active_scenario: str | None = None
    """Where the app's manual measurements go."""
    profile: str = "quick"
    """Profile of the app's "Testar agora" button."""
    via: str = "all"
    """With more than one connection on, by which the app measures: ``all``, a kind (``ethernet``,
    ``wifi``) or a card."""
    only: dict[str, str] = field(default_factory=dict)
    """Of each scenario, whether the screens show only the cable (``ethernet``) or only the Wi-Fi
    (``wifi``). ``all`` is for the lists with every scenario."""
    dns_notice_off: str = ""
    """Address of the DNS whose notice the person hid from the home screen."""
    panel: str = ""
    """The panel the analysis opens with: the key of a ready-made one, or the id of a saved one.
    Empty for the comparison there is most to see in."""
    home_metric: str = "download_mbps"
    home_days: int = 7
    """What the chart of the home screen shows, and of how many days."""
    history_columns: tuple[str, ...] = ()
    """The columns of the history the person chose, in order; none for the usual ones."""
    copies_to: str = ""
    """A folder of the person's where the weekly copy also goes: a pen drive, a cloud."""
    cable_notice_off: str = ""
    """When the drop of the cable that the person says is solved started."""
    scene_notice_off: str = ""
    """Id of the first run after a change of the connection that the person said is fine."""
    services_on: bool = True
    """Measure how long it takes to connect to the services of the list."""
    services: tuple[str, ...] = ()
    """``name: address`` of each; empty for the usual ones (``targets.DEFAULT_SERVICES``)."""
    notify: str = "problems"
    """When a scheduled measurement ends: ``problems`` (and the end of a campaign), ``all`` or
    ``none``."""
    paused_until: str = ""
    """Every campaign waits until this moment (UTC), or until told to go on (``BY_HAND``)."""
    wait_when_busy: bool = True
    """The speed test of a campaign waits while this computer is using the internet."""
    quiet_days: str = "none"
    """On which days the speed is not tested from ``quiet_from`` to ``quiet_to``."""
    quiet_from: str = "09:00"
    quiet_to: str = "12:00"
    monthly_limit_gb: float = 0.0
    """How much the speed tests may take in a month; 0 for as much as they want."""
    speed_on_metered: bool = False
    watch_scenario: str | None = None
    """Whose connection the outage watch looks at."""
    watch_notify: str = "each"
    """What it tells: ``each`` outage (never at night), a ``daily`` summary, or ``none``."""
    map_show: str = ""
    plan_show: str = ""
    """What appears on the map and on the plan (``gui/plan/showing.py``); empty for the usual."""
    plan_wheel: str = "auto"
    """What the wheel does over the plan: ``zoom``, ``pan``, or ``auto`` to tell the mouse from
    the touchpad."""
    plan_letters: bool = True
    """A letter alone changes the tool."""
    plan_step: int = -1
    """Of the grid, in millimeters; -1 to follow how close the drawing is."""
    plan_magnet: bool = True
    plan_square: bool = True
    likes: dict[str, int] = field(default_factory=dict)
    """How much each question of the scoreboard matters to the person: 0, 1 or 3."""
    pair: tuple[str, ...] = ()
    """The two ISPs being compared; empty for the most natural two."""
    currency: str = ""
    """Before every price; empty for the one of the language."""
    step_off: str = ""
    """The next step of the comparison that the person hid from the home screen."""
    battery: str = "normal"
    """What a campaign does without the charger: ``normal``, only ``latency``, or ``wait``."""

    def medium(self, scenario_id: str | None) -> str:
        """``ethernet``, ``wifi``, or nothing for both together."""
        return self.only.get(scenario_id or "all", "")

    def with_medium(self, scenario_id: str | None, medium: str) -> Config:
        return replace(self, only={**self.only, scenario_id or "all": medium})

    def with_(self, **changes: Any) -> Config:
        return replace(self, **changes)


def config_path() -> Path:
    return paths.config_dir() / "config.toml"


def load(path: Path | None = None) -> Config:
    target = path or config_path()
    try:
        data: dict[str, Any] = tomllib.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Config()
    except OSError, tomllib.TOMLDecodeError, UnicodeDecodeError:
        return Config()
    return _from_dict(data)


def _from_dict(data: dict[str, Any]) -> Config:
    general = data.get("general", {})
    throughput = data.get("throughput", {})
    export = data.get("export", {})
    app = data.get("app", {})
    provider = str(throughput.get("provider", "cloudflare"))
    theme = str(general.get("theme", "system"))
    profile = str(app.get("profile", "quick"))
    active = app.get("active_scenario")
    campaigns = data.get("campaigns", {})
    notify = str(campaigns.get("notify", "problems"))
    services = data.get("services", {})
    listed = services.get("list", ())
    watch = data.get("watch", {})
    watched, watch_notify = watch.get("scenario"), str(watch.get("notify", "each"))
    quiet = str(campaigns.get("quiet_days", "none"))
    battery = str(campaigns.get("battery", "normal"))
    only = data.get("only", {})
    plan = data.get("plan", {})
    wheel, step = str(plan.get("wheel", "auto")), plan.get("step", -1)
    choosing = data.get("choosing", {})
    likes, pair = choosing.get("likes", {}), choosing.get("pair", ())
    phone, updates = data.get("phone", {}), data.get("updates", {})
    size, hidden = general.get("size", 100), app.get("home_hidden", ())
    columns, home_days = app.get("history_columns", ()), app.get("home_days", 7)
    try:
        hops = max(0, int(export.get("trim_route_hops", 2)))
    except TypeError, ValueError:
        hops = 2
    try:
        limit = max(0.0, float(campaigns.get("monthly_limit_gb", 0)))
    except TypeError, ValueError:
        limit = 0.0

    def clock(key: str, usual: str) -> str:
        value = str(campaigns.get(key, usual))
        return value if _CLOCK.fullmatch(value) else usual

    return Config(
        language=str(general.get("language", "pt_BR")),
        theme=theme if theme in THEMES else "system",
        size=size if size in SIZES else 100,
        menu="narrow" if general.get("menu") == "narrow" else "wide",
        window=str(general.get("window", "")),
        tray=bool(general.get("tray", False)),
        news_seen=str(general.get("news_seen", "")),
        updates=str(updates.get("look", "")),
        updates_at=str(updates.get("looked_at", "")),
        updates_found=str(updates.get("found", "")),
        updates_off=str(updates.get("not_this", "")),
        seen_at=str(app.get("seen_at", "")),
        cleanup_since=str(app.get("cleanup_since", "")),
        phone=bool(phone.get("on", False)),
        phone_topic=str(phone.get("topic", "")),
        phone_server=str(phone.get("server", NTFY)) or NTFY,
        home_hidden=tuple(str(x) for x in hidden) if isinstance(hidden, list) else (),
        provider=provider if provider in PROVIDERS else "cloudflare",
        ndt7_consent=bool(throughput.get("ndt7_consent", False)),
        trim_route_hops=hops,
        onboarded=bool(app.get("onboarded", False)),
        active_scenario=str(active) if active else None,
        profile=profile if profile in PROFILES else "quick",
        via=str(app.get("via", "all")) or "all",
        only={str(k): str(v) for k, v in only.items() if v in MEDIA}
        if isinstance(only, dict)
        else {},
        dns_notice_off=str(app.get("dns_notice_off", "")),
        scene_notice_off=str(app.get("scene_notice_off", "")),
        cable_notice_off=str(app.get("cable_notice_off", "")),
        copies_to=str(data.get("backup", {}).get("copies_to", "")),
        home_metric=str(app.get("home_metric", "download_mbps")),
        home_days=home_days if isinstance(home_days, int) else 7,
        history_columns=tuple(str(c) for c in columns) if isinstance(columns, list) else (),
        panel=str(app.get("panel", "")),
        services_on=bool(services.get("enabled", True)),
        services=tuple(str(x) for x in listed) if isinstance(listed, list) else (),
        notify=notify if notify in NOTIFY else "problems",
        watch_scenario=str(watched) if watched else None,
        watch_notify=watch_notify if watch_notify in WATCH_NOTIFY else "each",
        paused_until=str(campaigns.get("paused_until", "")),
        wait_when_busy=bool(campaigns.get("wait_when_busy", True)),
        quiet_days=quiet if quiet in QUIET_DAYS else "none",
        quiet_from=clock("quiet_from", "09:00"),
        quiet_to=clock("quiet_to", "12:00"),
        monthly_limit_gb=limit if math.isfinite(limit) else 0.0,
        speed_on_metered=bool(campaigns.get("speed_on_metered", False)),
        battery=battery if battery in BATTERY else "normal",
        likes={str(k): v for k, v in likes.items() if v in (0, 1, 3)}
        if isinstance(likes, dict)
        else {},
        pair=tuple(str(x) for x in pair) if isinstance(pair, list) and len(pair) == 2 else (),
        currency=str(choosing.get("currency", ""))[:4],
        step_off=str(choosing.get("step_off", "")),
        map_show=str(plan.get("map_show", "")),
        plan_show=str(plan.get("plan_show", "")),
        plan_wheel=wheel if wheel in WHEELS else "auto",
        plan_letters=bool(plan.get("letters", True)),
        plan_step=step if isinstance(step, int) and -1 <= step <= 1000 else -1,
        plan_magnet=bool(plan.get("magnet", True)),
        plan_square=bool(plan.get("square", True)),
    )


def save(config: Config, path: Path | None = None) -> Path:
    """Write the choices, keeping every key this version does not know (and the others' order).

    The file is replaced in one step: a crash halfway never leaves half a configuration.
    """
    target = path or config_path()
    try:
        data: dict[str, Any] = tomllib.loads(target.read_text(encoding="utf-8"))
    except OSError, tomllib.TOMLDecodeError, UnicodeDecodeError:
        data = {}
    sections: dict[str, dict[str, Any]] = {
        "general": {
            "language": config.language,
            "theme": config.theme,
            "size": config.size,
            "menu": config.menu,
            "window": config.window or None,
            "tray": config.tray,
            "news_seen": config.news_seen or None,
        },
        "updates": {
            "look": config.updates or None,
            "looked_at": config.updates_at or None,
            "found": config.updates_found or None,
            "not_this": config.updates_off or None,
        },
        "throughput": {"provider": config.provider, "ndt7_consent": config.ndt7_consent},
        "export": {"trim_route_hops": config.trim_route_hops},
        "plan": {
            "map_show": config.map_show,
            "plan_show": config.plan_show,
            "wheel": config.plan_wheel,
            "letters": config.plan_letters,
            "step": config.plan_step,
            "magnet": config.plan_magnet,
            "square": config.plan_square,
        },
        "app": {
            "onboarded": config.onboarded,
            "active_scenario": config.active_scenario,
            "profile": config.profile,
            "via": config.via,
            "dns_notice_off": config.dns_notice_off or None,
            "scene_notice_off": config.scene_notice_off or None,
            "cable_notice_off": config.cable_notice_off or None,
            "home_metric": config.home_metric,
            "home_days": config.home_days,
            "home_hidden": list(config.home_hidden) or None,
            "history_columns": list(config.history_columns) or None,
            "seen_at": config.seen_at or None,
            "cleanup_since": config.cleanup_since or None,
            "panel": config.panel or None,
        },
        "only": {key: medium or None for key, medium in config.only.items()},
        "choosing": {
            "likes": dict(config.likes) or None,
            "pair": list(config.pair) or None,
            "currency": config.currency or None,
            "step_off": config.step_off or None,
        },
        "services": {
            "enabled": config.services_on,
            "list": list(config.services) or None,
        },
        "phone": {
            "on": config.phone,
            "topic": config.phone_topic or None,
            "server": config.phone_server if config.phone_server != NTFY else None,
        },
        "backup": {"copies_to": config.copies_to or None},
        "watch": {"scenario": config.watch_scenario, "notify": config.watch_notify},
        "campaigns": {
            "notify": config.notify,
            "paused_until": config.paused_until or None,
            "wait_when_busy": config.wait_when_busy,
            "quiet_days": config.quiet_days,
            "quiet_from": config.quiet_from,
            "quiet_to": config.quiet_to,
            "monthly_limit_gb": config.monthly_limit_gb,
            "speed_on_metered": config.speed_on_metered,
            "battery": config.battery,
        },
    }
    for name, values in sections.items():
        table = data.setdefault(name, {})
        if not isinstance(table, dict):
            table = data[name] = {}
        for key, value in values.items():
            if value is None:
                table.pop(key, None)
            else:
                table[key] = value
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".toml.tmp")
    temporary.write_text(dumps(data), encoding="utf-8")
    temporary.replace(target)
    return target


def text() -> str:
    """The choices as they are written, to go along in a backup."""
    try:
        return config_path().read_text(encoding="utf-8")
    except OSError, UnicodeDecodeError:
        return ""


def dumps(data: dict[str, Any]) -> str:
    """TOML for what ``config.toml`` holds: tables of strings, numbers, booleans and lists."""
    lines: list[str] = []
    plain = {k: v for k, v in data.items() if not isinstance(v, dict)}
    for key, value in plain.items():
        lines.append(f"{_key(key)} = {_value(value)}")
    for name, table in data.items():
        if isinstance(table, dict):
            _table(lines, [name], table)
    return "\n".join(lines).lstrip("\n") + "\n"


def _table(lines: list[str], names: list[str], table: dict[str, Any]) -> None:
    if lines:
        lines.append("")
    lines.append(f"[{'.'.join(_key(n) for n in names)}]")
    for key, value in table.items():
        if not isinstance(value, dict):
            lines.append(f"{_key(key)} = {_value(value)}")
    for key, value in table.items():
        if isinstance(value, dict):
            _table(lines, [*names, key], value)


def _key(name: str) -> str:
    if name and all(c.isalnum() or c in "_-" for c in name) and name.isascii():
        return name
    return json.dumps(name, ensure_ascii=False)


def _value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return repr(value)
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    # A JSON string is a valid TOML basic string (same escapes) once kept on one line.
    return json.dumps(str(value), ensure_ascii=False)
