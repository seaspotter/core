from unittest.mock import call, patch

import pytest

from modules.common.modbus import ModbusDataType
from modules.consumers.cta.cta_terra.config import CtaTerra, CtaTerraConfiguration
from modules.consumers.cta.cta_terra.consumer import create_consumer

MODULE = "modules.consumers.cta.cta_terra.consumer"


def test_update_converts_register_to_watt():
    with patch(f"{MODULE}.ModbusTcpClient_") as client_factory:
        client = client_factory.return_value
        client.read_holding_registers.return_value = 23
        consumer = create_consumer(CtaTerra(configuration=CtaTerraConfiguration(modbus_id=3)))
        state = consumer.module_updater()

    client.read_holding_registers.assert_called_once_with(802, ModbusDataType.INT_16, unit=3)
    assert state.power == 2300


@pytest.mark.parametrize("action, expected_state", [("module_switch_on", 4), ("module_switch_off", 1)])
def test_switch_writes_sg_ready_state(action, expected_state):
    with patch(f"{MODULE}.ModbusTcpClient_") as client_factory, \
            patch(f"{MODULE}.timecheck.create_timestamp", return_value=1234567.8):
        client = client_factory.return_value
        configuration = CtaTerraConfiguration(modbus_id=2, switch_on_state=4)
        consumer = create_consumer(CtaTerra(configuration=configuration))
        getattr(consumer, action)()

    assert client.write_register.call_args_list == [
        call(50, 4567, data_type=ModbusDataType.INT_16, unit=2),
        call(2, expected_state, data_type=ModbusDataType.INT_16, unit=2),
    ]


def test_default_states_are_automatik_and_gesperrt():
    with patch(f"{MODULE}.ModbusTcpClient_") as client_factory:
        client = client_factory.return_value
        consumer = create_consumer(CtaTerra())
        consumer.module_switch_on()
        consumer.module_switch_off()

    sg_ready_writes = [c.args[1] for c in client.write_register.call_args_list if c.args[0] == 2]
    assert sg_ready_writes == [2, 1]


def test_watchdog_changes_between_cycles():
    with patch(f"{MODULE}.ModbusTcpClient_") as client_factory, \
            patch(f"{MODULE}.timecheck.create_timestamp", side_effect=[1000.0, 1010.0]):
        client = client_factory.return_value
        consumer = create_consumer(CtaTerra())
        consumer.module_switch_on()
        consumer.module_switch_on()

    watchdog_writes = [c.args[1] for c in client.write_register.call_args_list if c.args[0] == 50]
    assert watchdog_writes == [1000, 1010]
