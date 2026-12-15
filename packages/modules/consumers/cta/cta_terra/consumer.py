#!/usr/bin/env python3
import logging
from typing import Optional

from helpermodules import timecheck
from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_state import ConsumerState
from modules.common.configurable_consumer import ConfigurableConsumer
from modules.common.modbus import ModbusDataType, ModbusTcpClient_
from modules.consumers.cta.cta_terra.config import CtaTerra

log = logging.getLogger(__name__)


def create_consumer(config: CtaTerra):
    client: Optional[ModbusTcpClient_] = None

    def initializer():
        nonlocal client
        client = ModbusTcpClient_(config.configuration.ip_address, config.configuration.port)

    def update() -> ConsumerState:
        # Reg 802: elektrische Leistungsaufnahme [kW], Auflösung 0,1 kW
        power = client.read_holding_registers(
            802, ModbusDataType.INT_16, unit=config.configuration.modbus_id) * 100
        return ConsumerState(power=power)

    def set_sg_ready(state: int) -> None:
        unit = config.configuration.modbus_id
        # Reg 50: Watchdog, laut Anleitung für die schreibbaren Parameter zyklisch zu ändern.
        # Reg 2 ist in der Anleitung nur mit FC 06 (Schreiben) aufgeführt, daher wird der Zustand
        # bei jedem Aufruf geschrieben statt zurückgelesen.
        client.write_register(50, int(timecheck.create_timestamp()) % 10000,
                              data_type=ModbusDataType.INT_16, unit=unit)
        client.write_register(2, state, data_type=ModbusDataType.INT_16, unit=unit)

    def switch_on() -> None:
        set_sg_ready(config.configuration.switch_on_state)

    def switch_off() -> None:
        # SG-Ready 1 = Gesperrt
        set_sg_ready(1)

    return ConfigurableConsumer(consumer_config=config,
                                initializer=initializer,
                                update=update,
                                switch_on=switch_on,
                                switch_off=switch_off)


device_descriptor = DeviceDescriptor(configuration_factory=CtaTerra)
