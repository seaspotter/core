import re
from typing import Dict, List, Optional

from dataclass_utils import asdict
from helpermodules.auto_str import auto_str
from helpermodules.pub import Pub
from modules.common.io_setup import IoDeviceSetup

IoPins = Dict[str, Dict[str, bool]]

PIN_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


class KnxConfiguration:
    def __init__(self,
                 host: Optional[str] = None,
                 port: int = 3671,
                 inputs: Optional[List[Dict[str, str]]] = None,
                 outputs: Optional[List[Dict[str, str]]] = None) -> None:
        self.host = host
        self.port = port
        # Eintrag: {"name": Name des Eingangs, "status_ga": Gruppenadresse des Status}
        self.inputs = inputs or []
        # Eintrag: {"name": Name des Ausgangs, "write_ga": Gruppenadresse zum Schalten,
        #           "status_ga": Gruppenadresse des Status}
        self.outputs = outputs or []


def init_input_pins(configuration: KnxConfiguration) -> IoPins:
    return {"analog": {}, "digital": {entry["name"]: False for entry in configuration.inputs}}


def init_output_pins(configuration: KnxConfiguration) -> IoPins:
    return {"analog": {}, "digital": {entry["name"]: False for entry in configuration.outputs}}


def sync_pins_with_configuration(config: "Knx") -> None:
    """Die Ein- und Ausgänge ergeben sich aus der Konfiguration. Weichen sie in der gespeicherten Konfiguration ab,
    wird diese korrigiert und neu veröffentlicht."""
    expected_input = init_input_pins(config.configuration)
    expected_output = init_output_pins(config.configuration)
    if (set(config.input.get("digital", {})) != set(expected_input["digital"]) or
            set(config.output.get("digital", {})) != set(expected_output["digital"])):
        config.input = expected_input
        config.output = expected_output
        Pub().pub(f"openWB/set/system/io/{config.id}/config", asdict(config))


@auto_str
class Knx(IoDeviceSetup[KnxConfiguration]):
    def __init__(self,
                 name: str = "KNX",
                 type: str = "knx",
                 id: int = 0,
                 configuration: Optional[KnxConfiguration] = None,
                 input: Optional[IoPins] = None,
                 output: Optional[IoPins] = None) -> None:
        configuration = configuration or KnxConfiguration()
        if input is None:
            input = init_input_pins(configuration)
        if output is None:
            output = init_output_pins(configuration)
        super().__init__(name, type, id, configuration, input=input, output=output)
