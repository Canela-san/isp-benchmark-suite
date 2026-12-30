"""Connection context on Windows: ``GetAdaptersAddresses`` and the WlanAPI. No administrator.

Since Windows 11 24H2, the WlanAPI only gives the SSID, the BSSID and the signal to apps with the
Location permission (docs/plano/03-metodologia.md, 3.8). Without it the call is refused and the
Wi-Fi facts stay empty, marked ``location_permission``, so the app can explain and ask.
"""

from __future__ import annotations

import ctypes
import socket
import struct
import subprocess
import sys
import time
from ctypes import wintypes
from dataclasses import replace

import psutil

from ispbench.domain import Medium
from ispbench.egress import Link, current
from ispbench.netinfo import NetContext, is_vpn_name
from ispbench.netinfo.radio import Radio
from ispbench.netinfo.wifi import (
    Around,
    Heard,
    Seen,
    WifiInfo,
    channel_of,
    crowding,
    freq_of,
    standard_from_windows_phy,
    without_names,
)

# Imported only on Windows (netinfo.collect); the assert also makes mypy skip this file elsewhere.
assert sys.platform == "win32"  # noqa: S101

AF_UNSPEC = 0
AF_INET = 2
AF_INET6 = 23
GAA_FLAG_SKIP_ANYCAST = 0x2
GAA_FLAG_SKIP_MULTICAST = 0x4
GAA_FLAG_INCLUDE_GATEWAYS = 0x80
ERROR_BUFFER_OVERFLOW = 111
ERROR_ACCESS_DENIED = 5
IF_OPER_STATUS_UP = 1
IF_TYPE_ETHERNET = 6
IF_TYPE_PPP = 23
IF_TYPE_PROP_VIRTUAL = 53
IF_TYPE_IEEE80211 = 71
IF_TYPE_TUNNEL = 131
IF_TYPE_WWANPP = 243
IF_TYPE_WWANPP2 = 244
VPN_WORDS = (
    "vpn", "wireguard", "openvpn", "tap-windows", "anyconnect", "fortinet", "forticlient",
    "globalprotect", "pangp", "tailscale", "zerotier", "nordlynx", "proton", "wintun", "warp",
)  # fmt: skip


class SOCKET_ADDRESS(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (("lpSockaddr", ctypes.c_void_p), ("iSockaddrLength", ctypes.c_int))


class IP_ADAPTER_ADDRESS_ITEM(ctypes.Structure):  # noqa: N801 - Windows name
    """Shared layout of IP_ADAPTER_DNS_SERVER_ADDRESS and IP_ADAPTER_GATEWAY_ADDRESS."""


IP_ADAPTER_ADDRESS_ITEM._fields_ = (
    ("Length", ctypes.c_ulong),
    ("Reserved", ctypes.c_ulong),
    ("Next", ctypes.POINTER(IP_ADAPTER_ADDRESS_ITEM)),
    ("Address", SOCKET_ADDRESS),
)


class IP_ADAPTER_ADDRESSES(ctypes.Structure):  # noqa: N801 - Windows name
    pass


IP_ADAPTER_ADDRESSES._fields_ = (
    ("Length", ctypes.c_ulong),
    ("IfIndex", ctypes.c_ulong),
    ("Next", ctypes.POINTER(IP_ADAPTER_ADDRESSES)),
    ("AdapterName", ctypes.c_char_p),
    ("FirstUnicastAddress", ctypes.c_void_p),
    ("FirstAnycastAddress", ctypes.c_void_p),
    ("FirstMulticastAddress", ctypes.c_void_p),
    ("FirstDnsServerAddress", ctypes.POINTER(IP_ADAPTER_ADDRESS_ITEM)),
    ("DnsSuffix", ctypes.c_wchar_p),
    ("Description", ctypes.c_wchar_p),
    ("FriendlyName", ctypes.c_wchar_p),
    ("PhysicalAddress", ctypes.c_ubyte * 8),
    ("PhysicalAddressLength", ctypes.c_ulong),
    ("Flags", ctypes.c_ulong),
    ("Mtu", ctypes.c_ulong),
    ("IfType", ctypes.c_ulong),
    ("OperStatus", ctypes.c_int),
    ("Ipv6IfIndex", ctypes.c_ulong),
    ("ZoneIndices", ctypes.c_ulong * 16),
    ("FirstPrefix", ctypes.c_void_p),
    ("TransmitLinkSpeed", ctypes.c_ulonglong),
    ("ReceiveLinkSpeed", ctypes.c_ulonglong),
    ("FirstWinsServerAddress", ctypes.c_void_p),
    ("FirstGatewayAddress", ctypes.POINTER(IP_ADAPTER_ADDRESS_ITEM)),
    ("Ipv4Metric", ctypes.c_ulong),
    ("Ipv6Metric", ctypes.c_ulong),
)


def _sockaddr(address: SOCKET_ADDRESS) -> str | None:
    if not address.lpSockaddr or address.iSockaddrLength < 8:
        return None
    raw = ctypes.string_at(address.lpSockaddr, address.iSockaddrLength)
    family = struct.unpack_from("<H", raw)[0]
    if family == AF_INET and len(raw) >= 8:
        return socket.inet_ntop(socket.AF_INET, raw[4:8])
    if family == AF_INET6 and len(raw) >= 24:
        return socket.inet_ntop(socket.AF_INET6, raw[8:24])
    return None


def _items(first: ctypes._Pointer[IP_ADAPTER_ADDRESS_ITEM]) -> list[str]:
    found: list[str] = []
    node = first
    while node:
        address = _sockaddr(node.contents.Address)
        if address:
            found.append(address)
        node = node.contents.Next
    return found


class _Adapter:
    def __init__(self, raw: IP_ADAPTER_ADDRESSES) -> None:
        self.index = int(raw.IfIndex)
        self.name = raw.FriendlyName or ""
        self.description = raw.Description or ""
        self.if_type = int(raw.IfType)
        self.up = raw.OperStatus == IF_OPER_STATUS_UP
        self.speed_bps = int(raw.TransmitLinkSpeed)
        self.gateways = _items(raw.FirstGatewayAddress)
        self.dns = _items(raw.FirstDnsServerAddress)
        self.metric = int(raw.Ipv4Metric)
        self.guid = (raw.AdapterName or b"").decode("ascii", "replace")
        self.mtu = int(raw.Mtu)

    @property
    def is_vpn(self) -> bool:
        text = f"{self.name} {self.description}".lower()
        return (
            self.if_type in (IF_TYPE_PROP_VIRTUAL, IF_TYPE_TUNNEL, IF_TYPE_PPP)
            or any(word in text for word in VPN_WORDS)
            or is_vpn_name(self.name)
        )

    @property
    def kind(self) -> Medium:
        if self.if_type == IF_TYPE_IEEE80211:
            return Medium.WIFI
        if self.if_type in (IF_TYPE_WWANPP, IF_TYPE_WWANPP2):
            return Medium.CELLULAR
        if self.if_type == IF_TYPE_ETHERNET:
            return Medium.ETHERNET
        return Medium.OTHER

    def gateway(self, version: int) -> str | None:
        for gateway in self.gateways:
            if (":" in gateway) == (version == 6):
                return gateway
        return None


def _adapters() -> list[_Adapter]:
    iphlpapi = ctypes.WinDLL("iphlpapi")
    flags = GAA_FLAG_INCLUDE_GATEWAYS | GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST
    size = ctypes.c_ulong(16 * 1024)
    for _ in range(4):
        buffer = ctypes.create_string_buffer(size.value)
        result = iphlpapi.GetAdaptersAddresses(AF_UNSPEC, flags, None, buffer, ctypes.byref(size))
        if result == 0:
            break
        if result != ERROR_BUFFER_OVERFLOW:
            return []
    else:
        return []
    adapters: list[_Adapter] = []
    node = ctypes.cast(buffer, ctypes.POINTER(IP_ADAPTER_ADDRESSES))
    while node:
        adapters.append(_Adapter(node.contents))
        node = node.contents.Next
    return adapters


def _best_interface(destination: str) -> int | None:
    iphlpapi = ctypes.WinDLL("iphlpapi")
    index = wintypes.DWORD()
    address = struct.unpack("<I", socket.inet_aton(destination))[0]
    if iphlpapi.GetBestInterface(wintypes.DWORD(address), ctypes.byref(index)) != 0:
        return None
    return int(index.value)


# --- WlanAPI --------------------------------------------------------------------------------------


class GUID(ctypes.Structure):
    _fields_ = (
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    )


class WLAN_INTERFACE_INFO(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("InterfaceGuid", GUID),
        ("strInterfaceDescription", ctypes.c_wchar * 256),
        ("isState", ctypes.c_int),
    )


class WLAN_INTERFACE_INFO_LIST(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("dwNumberOfItems", wintypes.DWORD),
        ("dwIndex", wintypes.DWORD),
        ("InterfaceInfo", WLAN_INTERFACE_INFO * 1),
    )


class DOT11_SSID(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (("uSSIDLength", ctypes.c_ulong), ("ucSSID", ctypes.c_ubyte * 32))


class WLAN_ASSOCIATION_ATTRIBUTES(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("dot11Ssid", DOT11_SSID),
        ("dot11BssType", ctypes.c_int),
        ("dot11Bssid", ctypes.c_ubyte * 6),
        ("dot11PhyType", ctypes.c_int),
        ("uDot11PhyIndex", ctypes.c_ulong),
        ("wlanSignalQuality", ctypes.c_ulong),
        ("ulRxRate", ctypes.c_ulong),
        ("ulTxRate", ctypes.c_ulong),
    )


class WLAN_SECURITY_ATTRIBUTES(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("bSecurityEnabled", wintypes.BOOL),
        ("bOneXEnabled", wintypes.BOOL),
        ("dot11AuthAlgorithm", ctypes.c_int),
        ("dot11CipherAlgorithm", ctypes.c_int),
    )


class WLAN_CONNECTION_ATTRIBUTES(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("isState", ctypes.c_int),
        ("wlanConnectionMode", ctypes.c_int),
        ("strProfileName", ctypes.c_wchar * 256),
        ("wlanAssociationAttributes", WLAN_ASSOCIATION_ATTRIBUTES),
        ("wlanSecurityAttributes", WLAN_SECURITY_ATTRIBUTES),
    )


class WLAN_BSS_ENTRY(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("dot11Ssid", DOT11_SSID),
        ("uPhyId", ctypes.c_ulong),
        ("dot11Bssid", ctypes.c_ubyte * 6),
        ("dot11BssType", ctypes.c_int),
        ("dot11BssPhyType", ctypes.c_int),
        ("lRssi", ctypes.c_long),
        ("uLinkQuality", ctypes.c_ulong),
        ("bInRegDomain", ctypes.c_ubyte),
        ("usBeaconPeriod", ctypes.c_ushort),
        ("ullTimestamp", ctypes.c_ulonglong),
        ("ullHostTimestamp", ctypes.c_ulonglong),
        ("usCapabilityInformation", ctypes.c_ushort),
        ("ulChCenterFrequency", ctypes.c_ulong),
        ("wlanRateSet_uRateSetLength", ctypes.c_ulong),
        ("wlanRateSet_usRateSet", ctypes.c_ushort * 126),
        ("ulIeOffset", ctypes.c_ulong),
        ("ulIeSize", ctypes.c_ulong),
    )


class WLAN_BSS_LIST(ctypes.Structure):  # noqa: N801 - Windows name
    _fields_ = (
        ("dwTotalSize", wintypes.DWORD),
        ("dwNumberOfItems", wintypes.DWORD),
        ("wlanBssEntries", WLAN_BSS_ENTRY * 1),
    )


_OPCODE_CURRENT_CONNECTION = 7
_OPCODE_CHANNEL_NUMBER = 8
_WLAN_CONNECTED = 1
_BSS_TYPE_ANY = 3
SCAN_SECONDS = 4.0
"""Windows gives a scan this long to end."""


def _mac(raw: ctypes.Array[ctypes.c_ubyte]) -> str:
    return ":".join(f"{b:02x}" for b in bytes(raw))


def wifi_info(adapter_description: str) -> WifiInfo | None:
    try:
        wlan = ctypes.WinDLL("wlanapi")
    except OSError:
        return WifiInfo(problem="wlanapi_missing")
    handle = wintypes.HANDLE()
    negotiated = wintypes.DWORD()
    if wlan.WlanOpenHandle(2, None, ctypes.byref(negotiated), ctypes.byref(handle)) != 0:
        return WifiInfo(problem="wlan_service")
    interfaces = ctypes.POINTER(WLAN_INTERFACE_INFO_LIST)()
    try:
        if wlan.WlanEnumInterfaces(handle, None, ctypes.byref(interfaces)) != 0:
            return WifiInfo(problem="wlan_enum")
        try:
            count = interfaces.contents.dwNumberOfItems
            array = ctypes.cast(
                ctypes.byref(interfaces.contents.InterfaceInfo),
                ctypes.POINTER(WLAN_INTERFACE_INFO * count),
            ).contents
            chosen = next(
                (i for i in array if i.strInterfaceDescription == adapter_description),
                next((i for i in array if i.isState == _WLAN_CONNECTED), None),
            )
            if chosen is None:
                return None
            guid = GUID.from_buffer_copy(chosen.InterfaceGuid)
        finally:
            wlan.WlanFreeMemory(interfaces)
        return _connection(wlan, handle, guid)
    finally:
        wlan.WlanCloseHandle(handle, None)


def _connection(wlan: ctypes.WinDLL, handle: wintypes.HANDLE, guid: GUID) -> WifiInfo | None:
    size = wintypes.DWORD()
    data = ctypes.c_void_p()
    result = wlan.WlanQueryInterface(
        handle,
        ctypes.byref(guid),
        _OPCODE_CURRENT_CONNECTION,
        None,
        ctypes.byref(size),
        ctypes.byref(data),
        None,
    )
    if result == ERROR_ACCESS_DENIED:
        return WifiInfo(problem="location_permission")
    if result != 0 or not data.value:
        return None
    try:
        attributes = ctypes.cast(data, ctypes.POINTER(WLAN_CONNECTION_ATTRIBUTES)).contents
        if attributes.isState != _WLAN_CONNECTED:
            return None
        association = attributes.wlanAssociationAttributes
        ssid_raw = bytes(association.dot11Ssid.ucSSID[: association.dot11Ssid.uSSIDLength])
        ssid = ssid_raw.decode("utf-8", "replace") or None
        bssid = _mac(association.dot11Bssid)
        phy = int(association.dot11PhyType)
        rx = association.ulRxRate / 1000 if association.ulRxRate else None
        tx = association.ulTxRate / 1000 if association.ulTxRate else None
        ssid_struct = DOT11_SSID.from_buffer_copy(association.dot11Ssid)
        bss_type = int(association.dot11BssType)
        security = bool(attributes.wlanSecurityAttributes.bSecurityEnabled)
    finally:
        wlan.WlanFreeMemory(data)
    rssi, freq = _bss_signal(wlan, handle, guid, ssid_struct, bss_type, security, bssid)
    channel = _channel(wlan, handle, guid)
    if freq is None and channel is not None:
        freq = freq_of(channel, 2.4 if channel <= 14 else 5.0)
    return WifiInfo(
        standard=standard_from_windows_phy(phy, freq),
        freq_mhz=freq,
        channel=channel if channel is not None else channel_of(freq),
        rssi_dbm=rssi,
        tx_mbps=tx,
        rx_mbps=rx,
        ssid=ssid,
        bssid=None if bssid == "00:00:00:00:00:00" else bssid,
    )


def _channel(wlan: ctypes.WinDLL, handle: wintypes.HANDLE, guid: GUID) -> int | None:
    size = wintypes.DWORD()
    data = ctypes.c_void_p()
    result = wlan.WlanQueryInterface(
        handle,
        ctypes.byref(guid),
        _OPCODE_CHANNEL_NUMBER,
        None,
        ctypes.byref(size),
        ctypes.byref(data),
        None,
    )
    if result != 0 or not data.value:
        return None
    try:
        return int(ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong)).contents.value) or None
    finally:
        wlan.WlanFreeMemory(data)


def _bss_signal(
    wlan: ctypes.WinDLL,
    handle: wintypes.HANDLE,
    guid: GUID,
    ssid: DOT11_SSID,
    bss_type: int,
    security: bool,
    bssid: str,
) -> tuple[float | None, int | None]:
    """RSSI (dBm) and center frequency (MHz) of the access point in use."""
    entries = ctypes.POINTER(WLAN_BSS_LIST)()
    result = wlan.WlanGetNetworkBssList(
        handle,
        ctypes.byref(guid),
        ctypes.byref(ssid),
        bss_type,
        wintypes.BOOL(security),
        None,
        ctypes.byref(entries),
    )
    if result != 0 or not entries:
        return None, None
    try:
        count = entries.contents.dwNumberOfItems
        array = ctypes.cast(
            ctypes.byref(entries.contents.wlanBssEntries),
            ctypes.POINTER(WLAN_BSS_ENTRY * count),
        ).contents
        for entry in array:
            if _mac(entry.dot11Bssid) == bssid:
                freq = round(entry.ulChCenterFrequency / 1000) or None
                return float(entry.lRssi), freq
    finally:
        wlan.WlanFreeMemory(entries)
    return None, None


def look_around_windows(wifi: WifiInfo) -> Around | None:
    """Scan, wait for the card to listen to every channel, and count. Needs the Location
    permission, like the signal does."""
    if wifi.freq_mhz is None:
        return None
    seen = _scan(scan=True)
    if seen is None:
        return None
    others = [(s.freq_mhz, s.signal_dbm) for s in seen if s.address != wifi.bssid]
    return crowding(others, wifi.freq_mhz, wifi.width_mhz)


def heard_windows(wifi: WifiInfo, *, scan: bool) -> list[Heard] | None:
    seen = _scan(scan=scan)
    if seen is None:
        return None
    return without_names([replace(s, connected=s.address == wifi.bssid) for s in seen])


def _scan(*, scan: bool) -> list[Seen] | None:
    try:
        wlan = ctypes.WinDLL("wlanapi")
    except OSError:
        return None
    handle = wintypes.HANDLE()
    negotiated = wintypes.DWORD()
    if wlan.WlanOpenHandle(2, None, ctypes.byref(negotiated), ctypes.byref(handle)) != 0:
        return None
    try:
        guid = _connected_interface(wlan, handle)
        if guid is None:
            return None
        if scan and wlan.WlanScan(handle, ctypes.byref(guid), None, None, None) == 0:
            time.sleep(SCAN_SECONDS)
        return _in_sight(wlan, handle, guid)
    finally:
        wlan.WlanCloseHandle(handle, None)


def _connected_interface(wlan: ctypes.WinDLL, handle: wintypes.HANDLE) -> GUID | None:
    interfaces = ctypes.POINTER(WLAN_INTERFACE_INFO_LIST)()
    if wlan.WlanEnumInterfaces(handle, None, ctypes.byref(interfaces)) != 0:
        return None
    try:
        array = ctypes.cast(
            ctypes.byref(interfaces.contents.InterfaceInfo),
            ctypes.POINTER(WLAN_INTERFACE_INFO * interfaces.contents.dwNumberOfItems),
        ).contents
        chosen = next((i for i in array if i.isState == _WLAN_CONNECTED), None)
        return None if chosen is None else GUID.from_buffer_copy(chosen.InterfaceGuid)
    finally:
        wlan.WlanFreeMemory(interfaces)


def _in_sight(wlan: ctypes.WinDLL, handle: wintypes.HANDLE, guid: GUID) -> list[Seen] | None:
    """Every access point, with what tells the ones of this home from the others."""
    entries = ctypes.POINTER(WLAN_BSS_LIST)()
    result = wlan.WlanGetNetworkBssList(
        handle, ctypes.byref(guid), None, _BSS_TYPE_ANY, wintypes.BOOL(False), None,
        ctypes.byref(entries),
    )  # fmt: skip
    if result != 0 or not entries:
        return None
    try:
        array = ctypes.cast(
            ctypes.byref(entries.contents.wlanBssEntries),
            ctypes.POINTER(WLAN_BSS_ENTRY * entries.contents.dwNumberOfItems),
        ).contents
        return [
            Seen(
                False,
                bytes(e.dot11Ssid.ucSSID[: e.dot11Ssid.uSSIDLength]).hex(),
                _mac(e.dot11Bssid),
                round(e.ulChCenterFrequency / 1000),
                float(e.lRssi),
            )
            for e in array
        ]
    finally:
        wlan.WlanFreeMemory(entries)


def _usable(adapters: list[_Adapter]) -> list[_Adapter]:
    """The cards with a way to the internet, the preferred one first."""
    found = (a for a in adapters if a.up and a.gateway(4) and not a.is_vpn)
    return sorted(found, key=lambda a: a.metric)


def ports_windows() -> dict[str, float]:
    try:
        found = [a for a in _adapters() if a.kind is Medium.ETHERNET]
    except OSError:
        return {}
    # Without a cable Windows keeps the last speed, or says the largest number there is.
    return {a.name: a.speed_bps / 1e6 if a.up and a.speed_bps < 1e12 else 0.0 for a in found}


def links_windows() -> list[Link]:
    try:
        usable = [a for a in _usable(_adapters()) if a.kind is not Medium.OTHER]
        addresses = psutil.net_if_addrs()
    except OSError:
        return []

    def own(adapter: _Adapter, family: int) -> str | None:
        found = (a.address for a in addresses.get(adapter.name, ()) if a.family == family)
        # Not the link-local one: with it nothing reaches the internet.
        return next((a for a in found if not a.lower().startswith("fe80")), None)

    return [
        Link(a.name, a.kind, a.index, own(a, socket.AF_INET), own(a, socket.AF_INET6))
        for a in usable
    ]


def wifi_now_windows(name: str) -> WifiInfo | None:
    try:
        card = next((a for a in _adapters() if a.name == name), None)
    except OSError:
        return None
    return None if card is None else wifi_info(card.description)


def radio_windows(name: str) -> Radio | None:
    """The strength and the rates. Windows does not say the rest."""
    try:
        card = next((a for a in _adapters() if a.name == name), None)
    except OSError:
        return None
    wifi = wifi_info(card.description) if card is not None else None
    if wifi is None:
        return None
    return Radio(signal_dbm=wifi.rssi_dbm, rx_mbps=wifi.rx_mbps, tx_mbps=wifi.tx_mbps)


def metered_windows() -> bool | None:
    """Windows only tells it to its newer interface (WinRT), which PowerShell reaches."""
    kind = "Windows.Networking.Connectivity.NetworkInformation"
    script = (
        f"[void][{kind},Windows,ContentType=WindowsRuntime];"
        f"$p=[{kind}]::GetInternetConnectionProfile();"
        "if($p){[int]$p.GetConnectionCost().NetworkCostType}"
    )
    try:
        done = subprocess.run(  # noqa: S603 - fixed program and script
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],  # noqa: S607
            capture_output=True,
            text=True,
            errors="replace",
            timeout=20,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    # Unknown 0, Unrestricted 1, Fixed 2, Variable 3.
    return {"1": False, "2": True, "3": True}.get(done.stdout.strip())


def collect_windows(os_name: str) -> NetContext:
    from ispbench.netinfo.hardware_windows import adapter_info

    problems: list[str] = []
    try:
        adapters = [a for a in _adapters() if a.up]
    except OSError:
        return NetContext(os=os_name, problems=("adapters",))
    link = current()
    best_index = _best_interface("1.1.1.1") if link is None else link.index
    best = next((a for a in adapters if a.index == best_index), None)
    vpn = best is not None and best.is_vpn
    physical = [a for a in _usable(adapters) if link is None or a.index == link.index]
    chosen = physical[0] if physical else (best if best and not vpn else None)
    if chosen is None:
        return NetContext(os=os_name, vpn=vpn, problems=("no_default_route",))
    kind = chosen.kind
    wifi = wifi_info(chosen.description) if kind is Medium.WIFI else None
    if wifi is not None and wifi.problem:
        problems.append(f"wifi:{wifi.problem}")
    return NetContext(
        os=os_name,
        interface=chosen.name,
        iface_kind=kind,
        link_mbps=chosen.speed_bps / 1e6 if kind is not Medium.WIFI and chosen.speed_bps else None,
        gateway_v4=chosen.gateway(4),
        gateway_v6=chosen.gateway(6),
        vpn=vpn,
        vpn_interface=best.name if vpn and best else None,
        wifi=wifi,
        adapter=adapter_info(chosen.guid, chosen.description, chosen.mtu),
        dns_servers=tuple(chosen.dns),
        problems=tuple(problems),
    )
