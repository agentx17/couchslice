"""Which address a phone on the home network should use."""

import pytest

from phone_print import netinfo
from phone_print.netinfo import Adapter

# A PC as GetAdaptersAddresses reported it, addresses changed (getaddrinfo order:
# 100.64.0.10, 10.99.0.1, 10.0.0.50, 172.17.96.1, 172.26.208.1).
REAL = [
    Adapter("wg-home", "WireGuard Tunnel", 53, True, ("10.99.0.1",)),
    Adapter("Tailscale", "Tailscale Tunnel", 53, True, ("100.64.0.10",)),
    Adapter("NordLynx", "NordLynx Tunnel", 53, False, ("10.5.0.2",)),
    Adapter("Wi-Fi", "Intel(R) Wi-Fi 6E AX211 160MHz", 71, False, ("169.254.56.132",)),
    Adapter("Ethernet", "Intel(R) Ethernet Controller (3) I225-V", 6, True, ("10.0.0.50",)),
    Adapter("OpenVPN Data Channel Offload for NordVPN", "OpenVPN Data Channel Offload", 53,
            False, ("169.254.111.221",)),
    Adapter("Local Area Connection* 1", "Microsoft Wi-Fi Direct Virtual Adapter", 71, False,
            ("169.254.211.26",)),
    Adapter("Bluetooth Network Connection", "Bluetooth Device (Personal Area Network)", 6,
            False, ("169.254.159.242",)),
    Adapter("Loopback Pseudo-Interface 1", "Software Loopback Interface 1", 24, True,
            ("127.0.0.1",)),
    Adapter("vEthernet (WSL (Hyper-V firewall))", "Hyper-V Virtual Ethernet Adapter", 6, True,
            ("172.26.208.1",)),
    Adapter("vEthernet (Default Switch)", "Hyper-V Virtual Ethernet Adapter #2", 6, True,
            ("172.17.96.1",)),
]


def test_real_pc_picks_the_ethernet_lan_address():
    assert netinfo.home_candidates(REAL, "10.0.0.50") == ["10.0.0.50"]


def test_real_pc_without_a_route_still_skips_vpn_and_virtual_switches():
    assert netinfo.home_candidates(REAL, None) == ["10.0.0.50"]


def test_a_vpn_holding_the_default_route_is_not_used():
    assert netinfo.home_candidates(REAL, "10.99.0.1") == ["10.0.0.50"]


def test_two_real_adapters_route_first_and_both_offered():
    wifi = Adapter("Wi-Fi", "Intel(R) Wi-Fi 6E", 71, True, ("192.168.1.20",))
    both = REAL + [wifi]
    assert netinfo.home_candidates(both, "192.168.1.20") == ["192.168.1.20", "10.0.0.50"]
    assert netinfo.home_candidates(both, None) == ["10.0.0.50", "192.168.1.20"]


def test_down_adapters_and_public_or_cgnat_addresses_are_left_out():
    adapters = [Adapter("Ethernet", "Realtek", 6, False, ("192.168.1.2",)),
                Adapter("Ethernet 2", "Realtek", 6, True, ("8.8.4.4", "100.70.1.1"))]
    assert netinfo.home_candidates(adapters, "8.8.4.4") == []


def test_tailscale_address_from_the_real_pc():
    assert netinfo.tailscale_address(REAL) == "100.64.0.10"
    assert netinfo.tailscale_address(REAL[2:]) is None


def test_reading_this_pcs_adapters_works():
    found = netinfo.adapters()
    assert any("127.0.0.1" in a.addresses for a in found)


def test_only_a_virtual_switch_falls_back_to_the_default_route():
    external = [Adapter("vEthernet (External)", "Hyper-V Virtual Ethernet Adapter", 6, True,
                        ("192.168.1.40",)),
                Adapter("Tailscale", "Tailscale Tunnel", 53, True, ("100.64.0.10",))]
    assert netinfo.home_candidates(external, "192.168.1.40") == ["192.168.1.40"]
    assert netinfo.home_candidates(external, None) == []
    assert netinfo.home_candidates(external, "100.64.0.10") == []  # not private


def test_lan_address_is_the_one_with_a_router():
    plain = netinfo.Adapter("Ethernet", "Intel", 6, True, ("10.0.0.5",), (24,))
    routed = netinfo.Adapter("Wi-Fi", "Intel Wi-Fi", 71, True, ("192.168.1.5",), (24,),
                             ("192.168.1.1",))
    assert netinfo.lan_address([plain, routed], None) == "192.168.1.5"
    assert netinfo.lan_address([plain], None) == "10.0.0.5"
    assert netinfo.lan_address([], None) is None


# -- other VPNs a phone may use away from home ------------------------------------------

# As GetAdaptersAddresses reports them (friendly name, description, type). ZeroTier
# makes one Ethernet-type adapter per joined network, named after the network id;
# NetBird makes a WireGuard (Wintun) tunnel named wt0.
ZEROTIER = Adapter("ZeroTier One [a1b2c3d4e5f60001]", "ZeroTier Virtual Port", 6, True,
                   ("10.147.17.5",), (24,))
NETBIRD = Adapter("wt0", "WireGuard Tunnel", 53, True, ("100.92.10.4",), (16,))
PLAIN_WIREGUARD = Adapter("wg-home", "WireGuard Tunnel", 53, True, ("10.99.0.1",), (24,))


def test_zerotier_and_netbird_adapters_are_told_apart():
    adapters = [*REAL, ZEROTIER, NETBIRD]
    assert netinfo.vpn_addresses(adapters, "zerotier") == ["10.147.17.5"]
    assert netinfo.vpn_addresses(adapters, "netbird") == ["100.92.10.4"]
    assert netinfo.vpn_addresses(REAL, "zerotier") == []
    assert netinfo.vpn_addresses(REAL, "netbird") == []  # a WireGuard tunnel is not NetBird
    named = Adapter("NetBird", "NetBird Tunnel", 53, True, ("100.92.10.5",), (16,))
    assert netinfo.vpn_addresses([named], "netbird") == ["100.92.10.5"]


@pytest.mark.parametrize("adapter", [
    Adapter("NetBird", "NetBird", 6, True, ("10.20.0.4",), (24,), ("10.20.0.1",)),
    Adapter("wt0", "WT Network Adapter", 6, True, ("10.20.0.4",), (24,), ("10.20.0.1",)),
])
def test_netbird_on_a_private_range_is_never_a_home_address(adapter):
    assert not netinfo.is_real(adapter)
    assert netinfo.home_candidates([adapter], None) == []


def test_vpn_adapters_that_are_down_have_no_address():
    down = Adapter(ZEROTIER.name, ZEROTIER.description, 6, False, ZEROTIER.addresses, (24,))
    assert netinfo.vpn_addresses([down], "zerotier") == []


def test_vpn_networks_are_the_adapters_own_subnet():
    networks = netinfo.vpn_networks([ZEROTIER, NETBIRD], "zerotier")
    assert [(own, str(net)) for own, net in networks] == [("10.147.17.5", "10.147.17.0/24")]


def test_a_vpn_subnet_wider_than_a_16_or_unknown_is_not_trusted():
    wide = Adapter(ZEROTIER.name, ZEROTIER.description, 6, True, ("10.147.17.5",), (8,))
    unknown = Adapter(ZEROTIER.name, ZEROTIER.description, 6, True, ("10.147.17.5",), ())
    assert netinfo.vpn_networks([wide], "zerotier") == []
    assert netinfo.vpn_networks([unknown], "zerotier") == []


def test_a_vpn_subnet_outside_the_private_and_vpn_ranges_is_not_trusted():
    public = Adapter(ZEROTIER.name, ZEROTIER.description, 6, True, ("198.51.100.5",), (24,))
    cgnat = Adapter(ZEROTIER.name, ZEROTIER.description, 6, True, ("100.70.3.4",), (24,))
    assert netinfo.vpn_networks([public], "zerotier") == []
    assert [str(n) for _, n in netinfo.vpn_networks([cgnat], "zerotier")] == [
        "100.70.3.0/24"]


def test_zerotier_is_never_a_home_address():
    assert netinfo.home_candidates([ZEROTIER], None) == []


def test_netbird_is_not_taken_for_tailscale():
    assert netinfo.tailscale_address([NETBIRD]) is None
    assert netinfo.tailscale_address([NETBIRD, *REAL]) == "100.64.0.10"
    assert netinfo.tailscale_adapter_addresses([NETBIRD]) == []


@pytest.mark.parametrize("text, expected", [
    ("10.6.0.0/24", "10.6.0.0/24"),
    (" 10.6.0.1/24 ", "10.6.0.0/24"),
    ("192.168.50.0/24", "192.168.50.0/24"),
    ("172.20.0.0/16", "172.20.0.0/16"),
])
def test_an_extra_vpn_subnet_is_read(text, expected):
    assert netinfo.vpn_subnet(text) == expected


@pytest.mark.parametrize("text", [
    "", "10.0.0.0/8", "192.168.0.0/16", "172.16.0.0/12",  # whole private ranges
    "10.6.0.0/15", "0.0.0.0/0", "8.8.8.0/24", "100.64.0.0/24", "10.6.0.5",
    "10.6.0.0/31", "fd00::/64", "nonsense",
])
def test_whole_private_ranges_and_odd_subnets_are_refused(text):
    with pytest.raises(ValueError):
        netinfo.vpn_subnet(text)
