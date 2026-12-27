import pytest
from xknx.dpt import DPTBinary, DPTArray
from xknx.telegram import GroupAddress, Telegram
from xknx.telegram.apci import GroupValueRead, GroupValueResponse, GroupValueWrite

from modules.io_devices.knx.client import KnxTunnel, normalize_address


@pytest.fixture
def tunnel():
    tunnel = KnxTunnel("192.168.0.20", 3671, ["1/1/1", "2/1/2"])
    yield tunnel
    tunnel._loop.close()


def telegram(address: str, payload) -> Telegram:
    return Telegram(destination_address=GroupAddress(address), payload=payload)


@pytest.mark.parametrize("payload_class", [GroupValueWrite, GroupValueResponse])
@pytest.mark.parametrize("raw, expected", [(1, True), (0, False)])
def test_status_telegram_is_stored(tunnel, payload_class, raw, expected):
    tunnel._on_telegram(telegram("1/1/1", payload_class(DPTBinary(raw))))

    assert tunnel.value("1/1/1") is expected


def test_value_is_unknown_before_first_telegram(tunnel):
    assert tunnel.value("1/1/1") is None


@pytest.mark.parametrize("address, payload", [
    pytest.param("3/3/3", GroupValueWrite(DPTBinary(1)), id="fremde Adresse"),
    pytest.param("1/1/1", GroupValueRead(), id="Leseanfrage"),
    pytest.param("1/1/1", GroupValueWrite(DPTArray((1,))), id="kein 1-Bit-Wert"),
])
def test_other_telegrams_are_ignored(tunnel, address, payload):
    tunnel._on_telegram(telegram(address, payload))

    assert tunnel.value("1/1/1") is None
    assert tunnel._values == {}


def test_latest_telegram_wins(tunnel):
    tunnel._on_telegram(telegram("1/1/1", GroupValueWrite(DPTBinary(1))))
    tunnel._on_telegram(telegram("1/1/1", GroupValueResponse(DPTBinary(0))))

    assert tunnel.value("1/1/1") is False


def test_not_connected_before_start(tunnel):
    assert tunnel.connected is False


def test_invalid_address_is_rejected():
    with pytest.raises(ValueError):
        normalize_address("99/9/999")
    with pytest.raises(ValueError):
        KnxTunnel("192.168.0.20", 3671, ["abc"])


def test_address_is_normalized():
    assert normalize_address("1/1/1") == "1/1/1"
