"""0.8.13: link-local addresses (169.254.0.0/16, fe80::/10) are refused by the network guard even when an
admin chose them (integrations, a local feed or ntfy server, Apprise, the addresses a full backup brings back). The
local network and loopback chosen by an admin keep working."""
import pytest

from reviewarr import netguard


@pytest.mark.parametrize("host", ["169.254.169.254", "169.254.1.1", "fe80::1", "::ffff:169.254.169.254"])
def test_link_local_is_refused_even_when_an_admin_chose_it(host):
    with pytest.raises(netguard.NetError) as e:
        netguard.vetted(host, 80, {(host, 80)})
    assert "Link-local" in str(e.value)
    with pytest.raises(netguard.NetError):
        netguard.vetted(host, 80)


@pytest.mark.parametrize("host", ["192.168.1.10", "10.0.0.5", "127.0.0.1", "100.64.3.9", "fd12:3456::20"])
def test_the_admins_local_servers_still_work(host):
    fam, ip = netguard.vetted(host, 8080, {(host, 8080)})
    assert str(ip) == host
    with pytest.raises(netguard.NetError):   # without the admin's choice: refused as before
        netguard.vetted(host, 8080)


def test_a_name_that_answers_with_a_link_local_address_is_refused(monkeypatch):
    import ipaddress
    import socket
    monkeypatch.setattr(netguard, "_addresses", lambda h: [(socket.AF_INET, ipaddress.ip_address("169.254.169.254"))])
    with pytest.raises(netguard.NetError):
        netguard.check_url("http://metadata.example:80/latest", {("metadata.example", 80)})


def test_apprise_and_email_cannot_reach_link_local():
    with netguard.guarded({"169.254.169.254": {None}}) as g:
        with pytest.raises(netguard.Refused):
            netguard._guarded_connect(("169.254.169.254", 80), 1, g)
    assert g["refused"] == 1
