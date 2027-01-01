"""The scene of a run: which computer, which network card, which network, and how they were
(docs/plano/04-dados.md, 4.5).

One place turns what was stored into words, for the result screen, the command line and the lists,
and tells two scenes apart, so "what changed since the last time?" has the same answer everywhere.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from operator import attrgetter
from typing import Any

from ispbench import textfmt
from ispbench.domain import Computer, Medium, Run, RunBundle, RunPrivate, WifiStandard, flags
from ispbench.i18n import N_, tr, trn
from ispbench.labels import STANDARD_LABELS, medium_text
from ispbench.netinfo.hardware import joined
from ispbench.netinfo.wifi import band_of
from ispbench.targets import DNS_SYSTEM

FORMS = {
    "laptop": N_("Notebook"),
    "desktop": N_("Computador de mesa"),
    "tablet": N_("Tablet"),
    "server": N_("Servidor"),
}
POWER = {
    "saver": N_("economia de energia"),
    "balanced": N_("modo equilibrado"),
    "performance": N_("modo desempenho"),
}
DNS_NAMES = {
    "router": N_("roteador"),
    "cloudflare": "Cloudflare",
    "google": "Google",
    "quad9": "Quad9",
    "opendns": "OpenDNS",
    "adguard": "AdGuard",
    "other": N_("operadora ou outro"),
}


def computer_name(computer: Computer) -> str:
    """What the person calls it, or else what the maker does."""
    return (
        computer.name
        or joined(computer.maker, computer.model)
        or computer.cpu
        or tr("Computador sem nome")
    )


def band_text(band_ghz: float | None) -> str:
    if band_ghz is None:
        return ""
    return f"{textfmt.number(band_ghz, 1 if band_ghz % 1 else 0)} GHz"


def signal_of(run: Run) -> float | None:
    """The strength of the Wi-Fi during the run: the middle of its readings, or else the one at
    the start (runs made before 0.5.0)."""
    if run.iface_kind is not Medium.WIFI:
        return None
    middle = _part(run, "signal").get("median_dbm")
    return float(middle) if isinstance(middle, int | float) else run.wifi_rssi_dbm


def signal_word(rssi_dbm: float | None) -> str | None:
    if rssi_dbm is None:
        return None
    for limit, word in SIGNAL_WORDS:
        if rssi_dbm >= limit:
            return tr(word)
    return tr("muito fraco")


SIGNAL_WORDS = (
    (-55.0, N_("excelente")),
    (-67.0, N_("bom")),
    (-75.0, N_("fraco")),
)


# --- the connection of a run ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConnectionKind:
    """What makes two runs of one scenario comparable: cable with cable, Wi-Fi 6 at 5 GHz with
    Wi-Fi 6 at 5 GHz. Averaged together, they describe a connection that does not exist."""

    medium: Medium
    standard: WifiStandard | None = None
    band_ghz: float | None = None

    @property
    def key(self) -> str:
        return f"{self.medium}/{self.standard or ''}/{self.band_ghz or ''}"

    @property
    def name(self) -> str:
        return medium_text(self.medium, self.standard, self.band_ghz)

    @property
    def short(self) -> str:
        """For a narrow column: ``Wi-Fi 6``. The band only when it is all that is known."""
        return medium_text(self.medium, self.standard, None if self.standard else self.band_ghz)

    @property
    def order(self) -> tuple[int, int, float]:
        """Cable first, then the newest Wi-Fi: where a list of them stays in the same order."""
        media = (Medium.ETHERNET, Medium.WIFI, Medium.CELLULAR)
        first = media.index(self.medium) if self.medium in media else len(media)
        newest = -list(WifiStandard).index(self.standard) if self.standard else 1
        return first, newest, -(self.band_ghz or 0.0)

    def covers(self, other: ConnectionKind) -> bool:
        """Whether ``other``, which knows less, may be this one. A card that is resting does not
        always say which standard it is using."""
        return (
            self.medium is other.medium
            and other.standard in (None, self.standard)
            and other.band_ghz in (None, self.band_ghz)
        )


def connection_of(run: Run) -> ConnectionKind | None:
    if run.iface_kind in (None, Medium.OTHER):
        return None
    assert run.iface_kind is not None  # noqa: S101 - for the type checker
    return _kind(run.iface_kind, run.wifi_standard, run.wifi_freq_mhz)


@lru_cache(maxsize=512)
def _kind(
    medium: Medium, standard: WifiStandard | None, freq_mhz: int | None
) -> ConnectionKind:  # fmt: skip
    """A few of them, for thousands of runs."""
    return ConnectionKind(medium, standard, band_of(freq_mhz))


def medium_named(text: str) -> Medium | None:
    """The cable or the Wi-Fi as people write them, without a standard or a band."""
    word = "".join(c for c in text.casefold() if c.isalnum())
    return {
        "cabo": Medium.ETHERNET,
        "cable": Medium.ETHERNET,
        "ethernet": Medium.ETHERNET,
        "wifi": Medium.WIFI,
        "celular": Medium.CELLULAR,
        "cellular": Medium.CELLULAR,
    }.get(word)


def connection_names(runs: Sequence[Run]) -> list[str]:
    """A name for each run of one test. Two of the same kind (two cables) also say the card."""
    names = []
    for run in runs:
        kind = connection_of(run)
        names.append(kind.name if kind else tr("Conexão não registrada"))
    return [
        f"{name} · {_part(run, 'netinfo').get('interface') or n}" if names.count(name) > 1 else name
        for n, (name, run) in enumerate(zip(names, runs, strict=True), start=1)
    ]


# --- the facts of one run -------------------------------------------------------------------------


class Group(StrEnum):
    COMPUTER = "computer"
    ADAPTER = "adapter"
    NETWORK = "network"


GROUP_TITLES = {
    Group.COMPUTER: N_("Computador"),
    Group.ADAPTER: N_("Placa de rede"),
    Group.NETWORK: N_("Rede"),
}


@dataclass(frozen=True, slots=True)
class Fact:
    key: str
    group: Group
    label: str
    text: str
    same: tuple[object, ...] = ()
    """What tells it apart, the surest first: the first one known on both sides decides. Empty for
    what always varies a little, like the signal."""
    listed: bool = True
    """``False`` for what another fact already says, kept apart only to tell two scenes apart."""


def scene(bundle: RunBundle, private: RunPrivate | None = None) -> list[Fact]:
    """Everything known about where and with what a run was measured. What was not read (an older
    run, a system that does not say) is simply not in the list."""
    return [
        *_computer_facts(bundle),
        *_adapter_facts(bundle.run),
        *_network_facts(bundle, private or bundle.private),
    ]


def _part(run: Run, *names: str) -> Mapping[str, Any]:
    """A block of the context, empty when the run does not have it."""
    found: Any = run.context
    for name in names:
        found = found.get(name) if isinstance(found, Mapping) else None
    return found if isinstance(found, Mapping) else {}


def _computer_facts(bundle: RunBundle) -> Iterable[Fact]:
    run, computer = bundle.run, bundle.computer
    group = Group.COMPUTER
    now = _part(run, "computer")
    if computer is not None:
        yield Fact("computer", group, tr("Nome"), computer_name(computer), (computer.id,))
        if computer.name and (model := joined(computer.maker, computer.model)):
            yield Fact("model", group, tr("Modelo"), model)
        if computer.form in FORMS:
            yield Fact("form", group, tr("Tipo"), tr(FORMS[computer.form]))
        if computer.cpu:
            text = computer.cpu
            if computer.cores:
                text += ", " + trn("{n} núcleo", "{n} núcleos", computer.cores).format(
                    n=computer.cores
                )
            yield Fact("cpu", group, tr("Processador"), text)
        if computer.memory_gb:
            yield Fact("memory", group, tr("Memória"), f"{computer.memory_gb} GB")
    system = now.get("system") or run.os
    if system:
        yield Fact("system", group, tr("Sistema"), str(system), (now.get("system"),))
    power = _power_text(run, now)
    if power:
        state = (_part(run, "netinfo").get("on_battery"), now.get("power"))
        yield Fact("power", group, tr("Energia"), power, (state,))
    idle, load = now.get("cpu_idle_pct"), now.get("cpu_load_pct")
    if idle is not None or load is not None:
        parts = []
        if idle is not None:
            parts.append(tr("{pct} em repouso").format(pct=textfmt.pct(idle, 0)))
        if load is not None:
            parts.append(tr("{pct} no teste de velocidade").format(pct=textfmt.pct(load, 0)))
        yield Fact("cpu_use", group, tr("Uso do processador"), ", ".join(parts))


def _power_text(run: Run, now: Mapping[str, Any]) -> str:
    parts = []
    on_battery = _part(run, "netinfo").get("on_battery")
    if on_battery is True:
        charge = now.get("battery_pct")
        parts.append(
            tr("na bateria ({pct})").format(pct=textfmt.pct(charge, 0))
            if charge is not None
            else tr("na bateria")
        )
    elif on_battery is False:
        parts.append(tr("na tomada"))
    if now.get("power") in POWER:
        parts.append(tr(POWER[now["power"]]))
    return ", ".join(parts)


def _adapter_facts(run: Run) -> Iterable[Fact]:
    group = Group.ADAPTER
    card = _part(run, "adapter")
    wifi = _part(run, "netinfo", "wifi")
    if run.adapter_name:
        yield Fact(
            "adapter", group, tr("Modelo"), run.adapter_name, (run.adapter_key, run.adapter_name)
        )
    if card.get("bus") == "usb":
        text = "USB"
        if card.get("bus_mbps"):
            text = tr("USB, até {speed}").format(speed=textfmt.mbps(card["bus_mbps"]))
        yield Fact("bus", group, tr("Ligação"), text, (card.get("bus_mbps"),))
    if card.get("driver"):
        text = " ".join(str(card[k]) for k in ("driver", "driver_version") if card.get(k))
        yield Fact("driver", group, tr("Driver"), text, (text,))
    if card.get("firmware"):
        yield Fact("firmware", group, tr("Firmware"), str(card["firmware"]), (card["firmware"],))
    if run.link_mbps:
        text = textfmt.mbps(run.link_mbps)
        if card.get("duplex") == "half":
            text += ", half duplex"
        yield Fact("link", group, tr("Velocidade do cabo"), text, (text,))
    if run.wifi_rx_mbps or run.wifi_tx_mbps:
        yield Fact(
            "rates",
            group,
            tr("Velocidade do rádio"),
            tr("recebe a {down}, envia a {up}").format(
                down=textfmt.mbps(run.wifi_rx_mbps), up=textfmt.mbps(run.wifi_tx_mbps)
            ),
        )
    radio = _part(run, "radio")
    if radio.get("rx_load_mbps") or radio.get("tx_load_mbps"):
        yield Fact(
            "rates_load",
            group,
            tr("Velocidade do rádio no teste"),
            tr("recebe a {down}, envia a {up}").format(
                down=textfmt.mbps(radio.get("rx_load_mbps")),
                up=textfmt.mbps(radio.get("tx_load_mbps")),
            ),
        )
    if radio.get("retry_pct") is not None:
        yield Fact("retries", group, tr("Reenvios do Wi-Fi"), textfmt.pct(radio["retry_pct"]))
    if wifi.get("streams"):
        yield Fact("streams", group, tr("Antenas em uso"), str(wifi["streams"]))
    if wifi.get("power_save") is not None:
        saving = bool(wifi["power_save"])
        text = tr("ligada") if saving else tr("desligada")
        yield Fact("power_save", group, tr("Economia de energia"), text, (saving,))
    if card.get("mtu"):
        yield Fact("mtu", group, "MTU", str(card["mtu"]), (card["mtu"],))
    if card.get("errors"):
        yield Fact("errors", group, tr("Pacotes com erro"), str(card["errors"]))


def _network_facts(bundle: RunBundle, private: RunPrivate | None) -> Iterable[Fact]:
    run = bundle.run
    group = Group.NETWORK
    if run.room:
        yield Fact("room", group, tr("Cômodo"), run.room, (run.room,))
    if run.iface_kind is not None:
        text = medium_text(run.iface_kind, run.wifi_standard, band_of(run.wifi_freq_mhz))
        yield Fact("medium", group, tr("Conexão"), text, (run.iface_kind,))
        if run.wifi_standard is not None:
            name = STANDARD_LABELS[run.wifi_standard]
            yield Fact(
                "standard", group, tr("Padrão do Wi-Fi"), name, (run.wifi_standard,), listed=False
            )
        band = band_of(run.wifi_freq_mhz)
        if band is not None:
            yield Fact("band", group, tr("Banda"), band_text(band), (band,), listed=False)
    if private is not None and private.ssid:
        yield Fact("ssid", group, tr("Nome da rede"), private.ssid, (private.ssid,))
    if run.wifi_channel:
        yield Fact("channel", group, tr("Canal"), str(run.wifi_channel), (run.wifi_channel,))
    if run.wifi_width_mhz:
        text = f"{run.wifi_width_mhz} MHz"
        yield Fact("width", group, tr("Largura do canal"), text, (run.wifi_width_mhz,))
    signal = signal_of(run)
    if signal is not None:
        text = f"{textfmt.number(signal, 0)} dBm ({signal_word(signal)})"
        yield Fact("signal", group, tr("Sinal"), text)
    radio = _part(run, "radio")
    if radio.get("noise_dbm") is not None:
        text = f"{textfmt.number(radio['noise_dbm'], 0)} dBm"
        if signal is not None:
            text += tr(" ({margin} dB abaixo do sinal)").format(
                margin=textfmt.number(max(0.0, signal - radio["noise_dbm"]), 0)
            )
        yield Fact("noise", group, tr("Ruído"), text)
    if radio.get("busy_pct") is not None:
        text = tr("{pct} do tempo").format(pct=textfmt.pct(radio["busy_pct"], 0))
        yield Fact("busy", group, tr("Canal ocupado por outros"), text)
    around = _part(run, "around")
    if around.get("networks") is not None:
        yield Fact("around", group, tr("Redes em volta"), _around_text(around))
    mac = private.gateway_mac if private is not None else None
    if run.router_name or mac:
        name = run.router_name or tr("não informa o modelo")
        yield Fact("router", group, tr("Roteador"), name, (mac, run.router_name))
    if run.isp_name_seen:
        yield Fact(
            "isp", group, tr("Operadora"), run.isp_name_seen, (run.isp_asn, run.isp_name_seen)
        )
    dns = next((s.address for s in bundle.latency if s.target_id == DNS_SYSTEM), None)
    owner = run.context.get("dns")
    if isinstance(owner, str) and owner in DNS_NAMES:
        # A VPN brings its own DNS: it says nothing about the connection below.
        same = () if flags.VPN in run.flags else (dns, owner)
        yield Fact("dns", group, "DNS", tr(DNS_NAMES[owner]), same)
    ipv6 = _part(run, "ipv6")
    if ipv6:
        works = bool(ipv6.get("works"))
        text = tr("funcionando") if works else (
            tr("configurado, sem resposta") if ipv6.get("route") else tr("sem IPv6")
        )  # fmt: skip
        yield Fact("ipv6", group, "IPv6", text, (works,))
    path = _part(run, "path")
    if path.get("read"):
        shared = bool(path.get("cgnat"))
        text = tr("dividido com outros clientes (CGNAT)") if shared else tr("só seu")
        yield Fact("cgnat", group, tr("Endereço na internet"), text, (shared,))
    if flags.VPN in run.flags:
        yield Fact("vpn", group, "VPN", tr("ligada"))


def _around_text(around: Mapping[str, Any]) -> str:
    total, sharing = int(around["networks"]), int(around.get("overlapping") or 0)
    if not total:
        return tr("nenhuma outra à vista")
    text = trn("{n} à vista", "{n} à vista", total).format(n=total)
    if not sharing:
        return text + tr(", nenhuma no mesmo canal")
    return text + trn(
        ", {n} dividindo o canal", ", {n} dividindo o canal", sharing
    ).format(n=sharing)  # fmt: skip


# --- two scenes apart -----------------------------------------------------------------------------

ANOTHER_SCENE = frozenset(
    {"computer", "adapter", "medium", "standard", "width", "ssid", "router", "isp", "dns"}
)
"""With one of these different, the runs measure different things. The rest (channel, band, driver)
may change by itself from one day to the next."""


@dataclass(frozen=True, slots=True)
class Change:
    key: str
    label: str
    before: str
    after: str

    @property
    def another_scene(self) -> bool:
        return self.key in ANOTHER_SCENE

    @property
    def sentence(self) -> str:
        return tr("{what}: de {before} para {after}").format(
            what=self.label, before=self.before, after=self.after
        )


def _differs(before: tuple[object, ...], after: tuple[object, ...]) -> bool:
    for old, new in zip(before, after, strict=False):
        if old is not None and new is not None:
            return old != new
    return False


def changes(before: Iterable[Fact], after: Iterable[Fact]) -> list[Change]:
    """What is different between two runs. A fact only one of them knows is not a change."""
    known = {f.key: f for f in before}
    found = []
    for fact in after:
        old = known.get(fact.key)
        if old is None or not _differs(old.same, fact.same):
            continue
        name = fact.label
        if fact.key in ("adapter", "driver", "firmware"):
            name = {
                "adapter": tr("Placa de rede"),
                "driver": tr("Driver da placa"),
                "firmware": tr("Firmware da placa"),
            }[fact.key]
        elif fact.key == "computer":
            name = tr("Computador")
        elif fact.key == "power_save":
            name = tr("Economia de energia do Wi-Fi")
        text = fact.text
        if text == old.text:
            text = tr("outro {name}").format(name=text)  # the same model, another device
        found.append(Change(fact.key, name, old.text, text))
    return found


# --- what the lists filter and compare by ---------------------------------------------------------


class Trait(StrEnum):
    COMPUTER = "computer"
    ADAPTER = "adapter"
    CONNECTION = "connection"
    NETWORK = "network"
    ROOM = "room"


@dataclass(frozen=True, slots=True)
class Scene:
    """What it takes to say to which computer, card, connection or network a run belongs."""

    computers: Mapping[str, Computer]
    private: Mapping[str, RunPrivate]

    def of(self, run: Run, trait: Trait) -> tuple[str, str] | None:
        """``(key, name)``, or ``None`` when the run does not know."""
        return _TRAITS[trait](self, run)

    def among(self, runs: Iterable[Run], trait: Trait) -> set[tuple[str, str] | None]:
        """The different ones of many runs: each is named once, and not once for each run."""
        if trait is Trait.NETWORK:  # its name is kept apart from the run
            return {self._network(run) for run in runs}
        says = attrgetter(*_SAYS[trait])
        return {self.of(run, trait) for run in {says(run): run for run in runs}.values()}

    def _computer(self, run: Run) -> tuple[str, str] | None:
        computer = self.computers.get(run.computer_id or "")
        return None if computer is None else (computer.id, computer_name(computer))

    def _adapter(self, run: Run) -> tuple[str, str] | None:
        key = run.adapter_key or run.adapter_name
        return None if key is None else (key, run.adapter_name or key)

    def _connection(self, run: Run) -> tuple[str, str] | None:
        kind = connection_of(run)
        return None if kind is None else (kind.key, kind.name)

    def _room(self, run: Run) -> tuple[str, str] | None:
        return None if run.room is None else (run.room, run.room)

    def _network(self, run: Run) -> tuple[str, str] | None:
        private = self.private.get(run.id)
        name = (private.ssid if private else None) or run.router_name
        return None if name is None else (name, name)


_SAYS = {
    Trait.COMPUTER: ("computer_id",),
    Trait.ADAPTER: ("adapter_key", "adapter_name"),
    Trait.CONNECTION: ("iface_kind", "wifi_standard", "wifi_freq_mhz"),
    Trait.ROOM: ("room",),
}
"""What of a run each of them is made of."""
_TRAITS: dict[Trait, Callable[[Scene, Run], tuple[str, str] | None]] = {
    Trait.COMPUTER: Scene._computer,
    Trait.ADAPTER: Scene._adapter,
    Trait.CONNECTION: Scene._connection,
    Trait.NETWORK: Scene._network,
    Trait.ROOM: Scene._room,
}
