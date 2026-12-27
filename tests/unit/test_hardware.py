"""What the app learns about the computer, the card, the router and the air around."""

from __future__ import annotations

import http.server
import re
import socket
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from ispbench import netinfo
from ispbench.netinfo import hardware, router
from ispbench.netinfo.hardware import CpuTime, digest, installed_gb, joined
from ispbench.netinfo.wifi import crowding, parse_iw_link, parse_nmcli_list
from ispbench.targets import dns_owner

GIB = 1024**3


@pytest.mark.parametrize(
    ("raw", "short"),
    [
        ("TOSHIBA CORPORATION", "Toshiba"),
        ("LENOVO", "Lenovo"),
        ("HP", "HP"),
        ("Dell Inc.", "Dell"),
        ("Intel Corporation", "Intel"),
        ("ASUSTeK COMPUTER INC.", "ASUSTeK"),
        ("Realtek Semiconductor Co., Ltd.", "Realtek"),
        ("To Be Filled By O.E.M.", None),
        ("Default string", None),
        ("", None),
    ],
)
def test_makers(raw: str, short: str | None) -> None:
    assert hardware.short_maker(raw) == short


@pytest.mark.parametrize(
    ("raw", "short"),
    [
        ("QCA6174 802.11ac Wireless Network Adapter", "QCA6174 802.11ac"),
        ("RTL8125 2.5GbE Controller", "RTL8125 2.5GbE"),
        ("RTL8111/8168 PCI Express Gigabit Ethernet Controller", "RTL8111/8168"),
        ("Intel(R) Wi-Fi 6E AX211 160MHz", "Intel Wi-Fi 6E AX211 160MHz"),
        ("Gigabit Network Connection", "Gigabit Network Connection"),  # nothing left to go by
    ],
)
def test_cards(raw: str, short: str) -> None:
    assert hardware.short_card(raw) == short


@pytest.mark.parametrize(
    ("raw", "short"),
    [
        ("Intel(R) Core(TM) i5-8250U CPU @ 1.60GHz", "Intel Core i5-8250U"),
        ("AMD Ryzen 7 5800X 8-Core Processor", "AMD Ryzen 7 5800X"),
        ("AMD Ryzen 7 5700U with Radeon Graphics", "AMD Ryzen 7 5700U"),
        ("Intel(R) Core(TM) Ultra 7 155H", "Intel Core Ultra 7 155H"),
    ],
)
def test_processors(raw: str, short: str) -> None:
    assert hardware.short_cpu(raw) == short


def test_the_maker_is_said_once() -> None:
    assert joined("Intel", "Intel Wi-Fi 6E AX211") == "Intel Wi-Fi 6E AX211"
    assert joined("Lenovo", "ThinkPad X1") == "Lenovo ThinkPad X1"
    assert joined(None, "X") == "X"
    assert joined(None, None) is None


def test_memory_is_the_size_on_the_box() -> None:
    for seen, bought in ((15.5, 16), (7.6, 8), (62.7, 64), (31.2, 32), (125.6, 128), (19.4, 20)):
        assert installed_gb(int(seen * GIB)) == bought


def test_the_id_recognizes_without_telling() -> None:
    machine = "0123456789abcdef0123456789abcdef"
    made = digest(machine)
    assert made == digest(machine.upper() + "\n")  # however the system writes it
    assert made != digest(machine[::-1])
    assert re.fullmatch(r"[0-9a-f]{32}", made)
    assert machine not in made


def test_processor_use() -> None:
    before = CpuTime(busy=10, total=100, own=1, wall=50)
    assert CpuTime(busy=14, total=108, own=2, wall=52).use_since(before) == (50.0, 50.0)
    assert before.use_since(before) is None


def test_this_computer(isolated_data_dir: Path) -> None:
    """On the real system, whatever it is: the same id twice, and nothing personal."""
    computer, moment = hardware.read_computer()
    again, _ = hardware.read_computer()
    assert computer.id == again.id
    assert computer.memory_gb is not None and computer.memory_gb >= 1
    assert moment.memory_used_pct is not None
    told = " ".join(str(getattr(computer, name)) for name in computer.__dataclass_fields__)
    assert socket.gethostname().lower() not in told.lower().split()
    if sys.platform == "win32":
        assert computer.system is not None and computer.system.startswith("Windows")
        assert computer.cpu is not None
    context = netinfo.collect()
    if context.connected:
        assert context.adapter is not None and context.adapter.mtu


# --- the card, from a made-up /sys ----------------------------------------------------------------

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="reads /sys")


def _write(folder: Path, **files: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name).write_text(text + "\n", encoding="utf-8")
    return folder


@linux_only
def test_a_pci_card(tmp_path: Path) -> None:
    from ispbench.netinfo.hardware_linux import adapter_info

    device = _write(tmp_path / "pci0", vendor="0x168c", device="0x003e")
    (tmp_path / "bus" / "pci").mkdir(parents=True)
    (tmp_path / "drivers" / "ath10k_pci").mkdir(parents=True)
    (device / "subsystem").symlink_to(tmp_path / "bus" / "pci")
    (device / "driver").symlink_to(tmp_path / "drivers" / "ath10k_pci")
    base = _write(tmp_path / "net" / "wlsim0", ifindex="7", mtu="1500")
    (base / "device").symlink_to(device)
    _write(
        tmp_path / "udev",
        n7="I:123\nE:ID_VENDOR_FROM_DATABASE=Qualcomm Atheros\n"
        "E:ID_MODEL_FROM_DATABASE=QCA6174 802.11ac Wireless Network Adapter",
    )
    card = adapter_info("wlsim0", tmp_path / "net", tmp_path / "udev")
    assert card.key == "pci:168c:003e"
    assert card.name == "Qualcomm Atheros QCA6174 802.11ac"
    assert (card.driver, card.mtu, card.bus_mbps) == ("ath10k_pci", 1500, None)


@linux_only
def test_a_usb_card_tells_what_its_port_can_do(tmp_path: Path) -> None:
    from ispbench.netinfo.hardware_linux import adapter_info

    port = _write(
        tmp_path / "usb1", idVendor="0bda", idProduct="8153", manufacturer="Realtek",
        product="USB 10/100/1000 LAN", speed="480",
    )  # fmt: skip
    device = _write(port / "1-1:1.0")
    (tmp_path / "bus" / "usb").mkdir(parents=True)
    (device / "subsystem").symlink_to(tmp_path / "bus" / "usb")
    base = _write(tmp_path / "net" / "ensim0", ifindex="8", mtu="1500", duplex="full")
    (base / "device").symlink_to(device)
    card = adapter_info("ensim0", tmp_path / "net", tmp_path / "udev")
    assert card.key == "usb:0bda:8153"
    assert (card.maker, card.bus_mbps, card.duplex) == ("Realtek", 480.0, "full")


@linux_only
def test_a_card_that_says_nothing(tmp_path: Path) -> None:
    from ispbench.netinfo.hardware_linux import adapter_info, form_of

    assert adapter_info("nada0", tmp_path, tmp_path).name is None
    assert (form_of("10"), form_of("3"), form_of("2"), form_of(None)) == (
        "laptop", "desktop", None, None,
    )  # fmt: skip


# --- the air around -------------------------------------------------------------------------------


def test_networks_that_share_the_channel() -> None:
    listed = parse_nmcli_list("*:5180 MHz:70\n :5200 MHz:80\n :5745 MHz:40\n :2437 MHz:90\nlixo\n")
    assert [used for used, _, _ in listed] == [True, False, False, False]
    others = [(freq, signal) for used, freq, signal in listed if not used]
    wide = crowding(others, 5180, 80)  # 36 to 48 is one block: 5200 is inside
    assert (wide.networks, wide.same_channel, wide.overlapping) == (3, 0, 1)
    assert wide.strongest_dbm == -60.0
    assert crowding(others, 5180, 20).overlapping == 0
    assert crowding(others, 5180, None).strongest_dbm is None
    assert crowding([(2437, -50.0), (2412, -50.0)], 2427, 20).overlapping == 2
    assert crowding([(2462, -50.0)], 2437, 20).overlapping == 0  # 6 and 11 do not touch
    assert crowding([(5955, -50.0)], 5180, 160).overlapping == 0


def test_antennas_in_use() -> None:
    def streams(rate: str) -> int | None:
        wifi = parse_iw_link(f"Connected to 02:00:00:00:00:01 (on w0)\n\tfreq: 5180\n\t{rate}\n")
        assert wifi is not None
        return wifi.streams

    assert streams("rx bitrate: 292.6 MBit/s VHT-MCS 6 80MHz short GI VHT-NSS 1") == 1
    assert streams("tx bitrate: 1729.4 MBit/s 160MHz HE-MCS 8 HE-NSS 2 HE-GI 0") == 2
    assert streams("tx bitrate: 300.0 MBit/s MCS 15 40MHz short GI") == 2
    assert streams("tx bitrate: 54.0 MBit/s") is None


def test_who_answers_the_dns() -> None:
    assert dns_owner("192.168.0.1", "192.168.0.1") == "router"
    assert dns_owner("10.0.0.53", "192.168.0.1") == "router"
    assert dns_owner("1.1.1.1", None) == "cloudflare"
    assert dns_owner("2001:4860:4860::8888", None) == "google"
    assert dns_owner("200.160.2.3", None) == "other"
    assert dns_owner(None, None) is None


# --- the router -----------------------------------------------------------------------------------

DESCRIPTION = """<?xml version="1.0"?><root><device>
<friendlyName>Casa da Ana</friendlyName><manufacturer>TP-Link Corporation</manufacturer>
<modelName>AX55 &amp; cia</modelName><serialNumber>SEGREDO123</serialNumber>
<deviceList><device><manufacturer>Outra</manufacturer><modelName>WAN</modelName></device>
</deviceList></device></root>"""


@pytest.fixture
def fake_router(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, str]]:
    """A router on this very computer: answers the question and serves its description."""
    answer = {"body": DESCRIPTION, "location": ""}

    class Pages(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200 if self.path == "/desc.xml" else 404)
            self.end_headers()
            self.wfile.write(answer["body"].encode())

        def log_message(self, *_: object) -> None:
            pass

    pages = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    threading.Thread(target=pages.serve_forever, daemon=True).start()
    answer["location"] = f"http://127.0.0.1:{pages.server_port}/desc.xml"
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", 0))
    udp.settimeout(5)
    port = udp.getsockname()[1]
    monkeypatch.setattr(router, "PORT", port)
    monkeypatch.setattr(router, "GROUP", ("127.0.0.1", port))

    def reply() -> None:
        try:
            _, source = udp.recvfrom(2048)
            text = f"HTTP/1.1 200 OK\r\nLOCATION: {answer['location']}\r\nST: x\r\n\r\n"
            udp.sendto(text.encode(), source)
        except OSError:
            pass

    thread = threading.Thread(target=reply, daemon=True)
    thread.start()
    yield answer
    pages.shutdown()
    pages.server_close()
    udp.close()
    thread.join(5)


def test_the_router_says_what_it_is(fake_router: dict[str, str]) -> None:
    found = router.find_router("127.0.0.1", timeout=3)
    assert found is not None
    assert found.name == "TP-Link AX55 & cia"
    assert "SEGREDO123" not in repr(found) and "Ana" not in repr(found)


def test_the_router_cannot_send_us_elsewhere(
    fake_router: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*_: object, **__: object) -> None:
        raise AssertionError("asked another address")

    fake_router["location"] = "http://203.0.113.7/desc.xml"
    monkeypatch.setattr("http.client.HTTPConnection", never)
    assert router.find_router("127.0.0.1", timeout=3) is None


def test_a_strange_description() -> None:
    assert router.parse_description("<html>nada aqui</html>") is None
    long = router.parse_description(f"<modelName>{'x' * 500}\x07</modelName>")
    assert long is not None and long.model is not None and len(long.model) == router.MAX_NAME


def test_a_router_that_does_not_answer() -> None:
    assert router.find_router("127.0.0.1", timeout=0.1) is None
