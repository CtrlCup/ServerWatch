"""Neustart jederzeit moeglich, Taster nie zu lang oder doppelt gedrueckt, Schwarm-Schluessel sicher und verstaendlich."""
import signal
import socket

import pytest

from simnet import POWER_BUTTON_PIN, RESET_BUTTON_PIN, remote_entry
from test_dashboard import discovered_pair, render

TEMPLATE_KEY = "hier-einen-langen-zufaelligen-schluessel-eintragen"
TEMPLATE_PASSWORD = "bitte-aendern"


def control(node, action, target="local", **kw):
    return node.post("/control", json={"target": target, "action": action}, **kw)


def buttons(card):
    return {b["text"]: not b["disabled"] for b in card["buttons"]}


def off_node(swarm, **kw):
    swarm.set_server("blackhole")
    n = swarm.add("Alpha", power=False, **kw)
    swarm.wait_ready(n)
    swarm.sleep(4000)
    return n


def assert_single_short_press(node):
    (pulse,) = node.pulses(POWER_BUTTON_PIN)
    assert 700 <= pulse[1] <= 1300, pulse


# ------------------------------------------------------------ Reset bei haengendem Server
@pytest.mark.parametrize("sense", ["true", "false"])
def test_hung_server_can_be_reset(swarm, tmp_path, sense):
    """Server hat Strom, antwortet aber nicht: Reset muss im Dashboard und im ESP moeglich sein."""
    swarm.set_server("blackhole")
    n = swarm.add("Alpha", power=True, cfg={"usePowerSense": sense})
    swarm.wait_ready(n)
    swarm.sleep(4000)
    (card,) = render(tmp_path, n)["cards"]
    assert buttons(card) == {"Reset": True, "Starten": sense == "false", "Herunterfahren": sense == "true"}
    assert control(n, "reset").status_code == 200
    assert swarm.wait_for(lambda: n.pulses(RESET_BUTTON_PIN), 3000)


def test_hung_remote_server_can_be_reset(swarm, tmp_path):
    swarm.set_server("blackhole")
    a, b = discovered_pair(swarm)
    card = next(c for c in render(tmp_path, a)["cards"] if c["title"] == "Beta")
    assert buttons(card)["Reset"]
    key, _ = remote_entry(a.status(), b)
    assert control(a, "reset", key, timeout_ms=15000).status_code == 200
    assert swarm.wait_for(lambda: b.pulses(RESET_BUTTON_PIN), 3000)


def test_reset_refused_when_power_sense_reports_off(swarm):
    n = off_node(swarm)
    assert control(n, "reset").status_code == 409


# ------------------------------------------------------------ Taster-Dauer und Doppeldruck
def test_press_stays_short_while_loop_is_blocked(swarm):
    """Ein Client, der seinen Body nie schickt, blockiert den WebServer 5 s. Der Taster muss trotzdem loslassen."""
    n = off_node(swarm)
    assert control(n, "power").status_code == 200
    with socket.create_connection((n.ip, 80 + swarm.port_offset)) as s:
        s.sendall(f"POST /control HTTP/1.1\r\nHost: {n.ip}\r\nContent-Type: application/json\r\n"
                  "Content-Length: 50\r\n\r\n".encode())
        swarm.sleep(7000)
    assert_single_short_press(n)


def test_press_stays_short_while_forwarding_to_frozen_remote(swarm):
    swarm.set_server("blackhole")
    a = swarm.add("Alpha", power=False)
    b = swarm.add("Beta")
    swarm.wait_ready(a, b)
    key = swarm.wait_for(lambda: remote_entry(a.status(), b)[0], 60000)
    b.proc.send_signal(signal.SIGSTOP)
    try:
        assert control(a, "power").status_code == 200
        assert control(a, "reset", key, timeout_ms=20000).status_code == 504
    finally:
        b.proc.send_signal(signal.SIGCONT)
    swarm.sleep(1500)
    assert_single_short_press(a)


@pytest.mark.parametrize("sense", ["true", "false"])
@pytest.mark.parametrize("sketch", ["ServerWatch_Multi", "Serverwatch"])
def test_second_start_does_not_switch_booting_server_off(swarm, sketch, sense):
    n = off_node(swarm, sketch=sketch, cfg={"usePowerSense": sense})

    def start():
        return control(n, "power") if sketch == "ServerWatch_Multi" else n.post("/poweron", json={})

    assert start().status_code == 200
    n.set_power(True)
    swarm.sleep(1000)
    r = start()
    assert r.status_code == 409 and r.json()["error"]
    swarm.sleep(1500)
    assert_single_short_press(n)


def test_start_possible_again_after_cooldown(swarm):
    n = off_node(swarm)
    assert control(n, "power").status_code == 200
    swarm.sleep(2000)
    assert control(n, "power").status_code == 409
    swarm.sleep(30000)
    assert control(n, "power").status_code == 200


def test_start_after_reset_does_not_switch_booting_server_off(swarm):
    """Ohne Spannungsabgriff wirkt der Server nach einem Reset kurz wie aus."""
    n = off_node(swarm, cfg={"usePowerSense": "false"})
    assert control(n, "reset").status_code == 200
    swarm.sleep(2000)
    assert control(n, "power").status_code == 409
    assert not n.pulses(POWER_BUTTON_PIN)


# ------------------------------------------------------------ Schwarm-Schluessel
def test_template_values_count_as_not_configured(swarm):
    n = swarm.add("Alpha", cfg={"webPassword": TEMPLATE_PASSWORD, "swarmKey": TEMPLATE_KEY})
    swarm.wait_ready(n)
    s = n.get("/api/status").json()
    assert (s["defaultCredentials"], s["swarmEnabled"]) == (True, False)
    assert n.get("/api/nonce", auth=None).status_code == 403


def test_template_values_match_secrets_example():
    import os
    from simnet import ROOT
    with open(os.path.join(ROOT, "secrets.example.h"), encoding="utf-8") as f:
        text = f.read()
    assert f'SWARM_KEY "{TEMPLATE_KEY}"' in text and f'WEB_PASSWORD "{TEMPLATE_PASSWORD}"' in text


def test_different_swarm_key_is_reported(swarm, tmp_path):
    a = swarm.add("Alpha")
    b = swarm.add("Beta", cfg={"swarmKey": "ein-anderer-schluessel-0123"})
    swarm.wait_ready(a, b)
    assert swarm.wait_for(lambda: a.get("/api/status").json().get("swarmKeyMismatch") == b.ip, 40000)
    assert remote_entry(a.status(), b) == (None, None)
    banner = render(tmp_path, a)["banner"]
    assert b.ip in banner and "SWARM_KEY" in banner
