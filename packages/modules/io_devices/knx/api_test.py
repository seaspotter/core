from typing import Dict, Iterable, List, Optional
from unittest.mock import Mock

import pytest

from modules.io_devices.knx import api
from modules.io_devices.knx.config import Knx, KnxConfiguration, sync_pins_with_configuration


class FakeTunnel:
    instances: List["FakeTunnel"] = []

    def __init__(self, host: str, port: int, status_addresses: Iterable[str]) -> None:
        self.host = host
        self.port = port
        self.status_addresses = set(status_addresses)
        self.values: Dict[str, bool] = {}
        self.connected = True
        self.started = False
        self.stopped = False
        self.written: List[tuple] = []
        self.read_requests: List[tuple] = []
        FakeTunnel.instances.append(self)

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True

    def value(self, address: str) -> Optional[bool]:
        return self.values.get(address)

    def request_read(self, addresses: Iterable[str], delay: float = 0) -> None:
        self.read_requests.append((list(addresses), delay))

    def write(self, address: str, value: bool) -> None:
        self.written.append((address, value))


def configuration(host: Optional[str] = "192.168.0.20") -> KnxConfiguration:
    return KnxConfiguration(
        host=host,
        inputs=[{"name": "EVU", "status_ga": "1/1/1"}],
        outputs=[{"name": "Wallbox", "write_ga": "2/1/1", "status_ga": "2/1/2"},
                 {"name": "Boiler", "write_ga": "2/1/3", "status_ga": "2/1/4"}])


@pytest.fixture(autouse=True)
def fake_environment(monkeypatch):
    FakeTunnel.instances = []
    monkeypatch.setattr(api, "KnxTunnel", FakeTunnel)
    monkeypatch.setattr(api, "FIRST_READ_WAIT_SECONDS", 0)
    monkeypatch.setattr("modules.io_devices.knx.config.Pub", Mock())
    monkeypatch.setattr("modules.common.configurable_io.Pub", Mock())
    monkeypatch.setattr("modules.common.configurable_io.store.get_io_value_store", Mock())


def create(config_: KnxConfiguration):
    return api.create_io(Knx(id=3, configuration=config_))


def test_tunnel_is_created_with_all_status_addresses():
    create(configuration())

    tunnel = FakeTunnel.instances[0]
    assert tunnel.started
    assert (tunnel.host, tunnel.port) == ("192.168.0.20", 3671)
    assert tunnel.status_addresses == {"1/1/1", "2/1/2", "2/1/4"}


def test_no_tunnel_without_host():
    io = create(configuration(host=None))

    assert FakeTunnel.instances == []
    with pytest.raises(ValueError, match="keine IP-Adresse"):
        io.component_reader()


def test_read_returns_known_status():
    io = create(configuration())
    tunnel = FakeTunnel.instances[0]
    tunnel.values = {"1/1/1": True, "2/1/2": False, "2/1/4": True}

    io.read()

    assert io.io_state.digital_input == {"EVU": True}
    assert io.io_state.digital_output == {"Wallbox": False, "Boiler": True}


def test_read_requests_missing_status_once_and_skips_unknown_pins():
    io = create(configuration())
    tunnel = FakeTunnel.instances[0]
    tunnel.values = {"1/1/1": True}

    io.read()
    io.read()

    assert len(tunnel.read_requests) == 1
    assert sorted(tunnel.read_requests[0][0]) == ["2/1/2", "2/1/4"]
    assert io.io_state.digital_input == {"EVU": True}
    assert io.io_state.digital_output is None


def test_read_reports_missing_connection():
    io = create(configuration())
    FakeTunnel.instances[0].connected = False

    with pytest.raises(ValueError, match="Keine Verbindung"):
        io.component_reader()


def test_write_sends_to_write_address_and_requests_status():
    io = create(configuration())
    tunnel = FakeTunnel.instances[0]

    io.write(None, {"Wallbox": True})

    assert tunnel.written == [("2/1/1", True)]
    assert tunnel.read_requests == [(["2/1/2"], api.READ_BACK_DELAY_SECONDS)]


def test_write_does_nothing_if_output_is_unchanged():
    io = create(configuration())
    tunnel = FakeTunnel.instances[0]
    tunnel.values = {"1/1/1": False, "2/1/2": True, "2/1/4": False}
    io.read()

    io.write(None, {"Wallbox": True, "Boiler": True})

    assert tunnel.written == [("2/1/3", True)]


def test_write_rejects_unknown_output():
    io = create(configuration())
    tunnel = FakeTunnel.instances[0]

    with pytest.raises(ValueError, match="nicht konfiguriert"):
        io.component_writer(None, {"Unbekannt": True})

    assert tunnel.written == []


def test_shutdown_stops_tunnel():
    io = create(configuration())

    io.shutdown()

    assert FakeTunnel.instances[0].stopped


def test_error_handler_reconnects_with_new_tunnel():
    io = create(configuration())

    io.error_timestamp = 0
    io.error_handler()

    assert len(FakeTunnel.instances) == 2
    assert FakeTunnel.instances[0].stopped
    assert FakeTunnel.instances[1].started


@pytest.mark.parametrize(
    "inputs, outputs, message",
    [
        pytest.param([{"name": "A B", "status_ga": "1/1/1"}], [], "ungültig", id="Leerzeichen im Namen"),
        pytest.param([{"name": "A/B", "status_ga": "1/1/1"}], [], "ungültig", id="Schrägstrich im Namen"),
        pytest.param([{"name": "A", "status_ga": "1/1/1"}, {"name": "A", "status_ga": "1/1/2"}], [], "mehrfach",
                     id="doppelter Name"),
        pytest.param([{"name": "A", "status_ga": "99/1/1"}], [], "Gruppenadresse", id="ungültige Statusadresse"),
        pytest.param([], [{"name": "A", "write_ga": "", "status_ga": "1/1/1"}], "Gruppenadresse",
                     id="fehlende Schreibadresse"),
    ])
def test_invalid_configuration_is_reported(inputs, outputs, message):
    io = create(KnxConfiguration(host="192.168.0.20", inputs=inputs, outputs=outputs))

    assert FakeTunnel.instances == []
    with pytest.raises(ValueError, match=message):
        io.component_reader()


def test_pins_follow_configuration():
    knx = Knx(id=3, configuration=configuration())

    assert knx.input == {"analog": {}, "digital": {"EVU": False}}
    assert knx.output == {"analog": {}, "digital": {"Wallbox": False, "Boiler": False}}


def test_stale_pins_are_corrected_and_published(monkeypatch):
    pub = Mock()
    monkeypatch.setattr("modules.io_devices.knx.config.Pub", Mock(return_value=pub))
    knx = Knx(id=3, configuration=configuration(),
              input={"analog": {}, "digital": {"Alt": False}}, output={"analog": {}, "digital": {}})

    sync_pins_with_configuration(knx)

    assert knx.input["digital"] == {"EVU": False}
    assert set(knx.output["digital"]) == {"Wallbox", "Boiler"}
    pub.pub.assert_called_once()
    assert pub.pub.call_args[0][0] == "openWB/set/system/io/3/config"
