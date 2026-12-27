#!/usr/bin/env python3
import logging
import time
from typing import Dict, List, Optional, Set

from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_state import IoState
from modules.common.configurable_io import ConfigurableIo
from modules.io_devices.knx.client import KnxTunnel, normalize_address
from modules.io_devices.knx.config import Knx, KnxConfiguration, PIN_NAME_PATTERN, sync_pins_with_configuration

log = logging.getLogger(__name__)

# Nach dem Start liegt noch kein Status vor. Auf die ersten Leseanfragen wird einmalig gewartet.
FIRST_READ_WAIT_SECONDS = 2
READ_BACK_DELAY_SECONDS = 1


def check_configuration(configuration: KnxConfiguration) -> None:
    for kind, entries, address_fields in (("Eingang", configuration.inputs, ("status_ga",)),
                                          ("Ausgang", configuration.outputs, ("write_ga", "status_ga"))):
        names: Set[str] = set()
        for entry in entries:
            name = entry.get("name", "")
            if not PIN_NAME_PATTERN.match(name):
                raise ValueError(f"Der Name '{name}' des {kind}s ist ungültig. Erlaubt sind Buchstaben, Ziffern, "
                                 "'_' und '-'.")
            if name in names:
                raise ValueError(f"Der Name '{name}' wird bei den {kind}en mehrfach verwendet.")
            names.add(name)
            for field in address_fields:
                try:
                    normalize_address(entry.get(field, ""))
                except ValueError as e:
                    raise ValueError(f"{kind} '{name}': {e}") from e


def create_io(config: Knx):
    tunnel: Optional[KnxTunnel] = None
    first_read = True
    warned: Set[str] = set()

    def status_addresses() -> Dict[str, str]:
        return {entry["name"]: entry["status_ga"]
                for entry in config.configuration.inputs + config.configuration.outputs}

    def shutdown() -> None:
        nonlocal tunnel
        if tunnel is not None:
            tunnel.stop()
            tunnel = None

    def initializer() -> None:
        nonlocal tunnel, first_read
        shutdown()
        first_read = True
        warned.clear()
        check_configuration(config.configuration)
        if config.configuration.host:
            tunnel = KnxTunnel(config.configuration.host, config.configuration.port,
                               [entry["status_ga"] for entry in config.configuration.inputs +
                                config.configuration.outputs])
            tunnel.start()

    def get_tunnel() -> KnxTunnel:
        if tunnel is None:
            check_configuration(config.configuration)
            raise ValueError("Es ist keine IP-Adresse oder kein Hostname konfiguriert.")
        if not tunnel.connected:
            raise ValueError(f"Keine Verbindung zum KNX-Gateway {config.configuration.host}. "
                             "Bitte IP-Adresse, Port und freie Tunnelverbindungen prüfen.")
        return tunnel

    def read_status(tunnel: KnxTunnel, entries: List[Dict[str, str]]) -> Dict[str, bool]:
        result = {}
        for entry in entries:
            value = tunnel.value(entry["status_ga"])
            if value is None:
                if entry["name"] not in warned:
                    warned.add(entry["name"])
                    log.warning(f"KNX-Gerät {config.name}: Für '{entry['name']}' ({entry['status_ga']}) liegt noch "
                                "kein Status vor.")
            else:
                warned.discard(entry["name"])
                result[entry["name"]] = value
        return result

    def read() -> IoState:
        nonlocal first_read
        active = get_tunnel()
        if first_read:
            first_read = False
            missing = [ga for ga in set(status_addresses().values()) if active.value(ga) is None]
            active.request_read(missing)
            deadline = time.monotonic() + FIRST_READ_WAIT_SECONDS
            while missing and time.monotonic() < deadline:
                time.sleep(0.1)
                missing = [ga for ga in missing if active.value(ga) is None]
        return IoState(digital_input=read_status(active, config.configuration.inputs) or None,
                       digital_output=read_status(active, config.configuration.outputs) or None)

    def write(analog_output: Optional[Dict[str, float]], digital_output: Optional[Dict[str, bool]]) -> None:
        if not digital_output:
            return
        active = get_tunnel()
        outputs = {entry["name"]: entry for entry in config.configuration.outputs}
        for pin in digital_output:
            if pin not in outputs:
                raise ValueError(f"Der Ausgang {pin} ist nicht konfiguriert.")
        for pin, value in digital_output.items():
            active.write(outputs[pin]["write_ga"], bool(value))
            active.request_read([outputs[pin]["status_ga"]], READ_BACK_DELAY_SECONDS)

    sync_pins_with_configuration(config)
    return ConfigurableIo(config=config, component_reader=read, component_writer=write,
                          initializer=initializer, error_handler=initializer, shutdown_handler=shutdown)


device_descriptor = DeviceDescriptor(configuration_factory=Knx)
