"""Feste IP-Adresse (ServerWatch_Multi). Die Simulation protokolliert WiFi.config() als Ereignis `wifi_config`,
die Knoten-IP selbst bleibt die Loopback-Adresse."""
import pytest

from simnet import remote_entry


def configs(node):
    return [e for _, e in node.events() if e.startswith("wifi_config ")]


def test_default_uses_dhcp(swarm):
    n = swarm.add("Alpha")
    swarm.wait_ready(n)
    assert configs(n) == []


def test_static_ip_is_applied_before_connecting(swarm):
    a = swarm.add("Alpha", cfg={"staticIP": "192.168.178.211"})
    b = swarm.add("Beta", cfg={"staticIP": "192.168.178.212"})
    swarm.wait_ready(a, b)
    assert configs(a) == ["wifi_config 192.168.178.211 192.168.178.1 255.255.255.0 192.168.178.1"]
    assert configs(b) == ["wifi_config 192.168.178.212 192.168.178.1 255.255.255.0 192.168.178.1"]
    log = a.serial()
    assert log.index("Feste IP: 192.168.178.211") < log.index("WiFi verbunden")
    assert swarm.wait_for(lambda: remote_entry(a.status(), b)[1], 40000), "Erkennung geht mit fester IP nicht mehr"


@pytest.mark.parametrize("cfg", [{"staticIP": "192.168.178.999"}, {"staticIP": "abc"},
                                 {"staticIP": "192.168.178.211", "staticGateway": ""},
                                 {"staticIP": "192.168.178.211", "staticSubnet": "255.255"}])
def test_invalid_static_ip_falls_back_to_dhcp(swarm, cfg):
    n = swarm.add("Alpha", cfg=cfg)
    swarm.wait_ready(n)
    assert configs(n) == []
    assert "feste IP ung" in n.serial()
