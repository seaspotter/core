from typing import Optional, Tuple

from control.consumer.consumer_data import ConsumerUsage
from helpermodules.auto_str import auto_str
from modules.common.consumer_setup import ConsumerSetup
from ..vendor import vendor_descriptor


@auto_str
class CtaTerraConfiguration:
    def __init__(self,
                 ip_address: Optional[str] = None,
                 port: int = 502,
                 modbus_id: int = 1,
                 switch_on_state: int = 2):
        self.ip_address = ip_address
        self.port = port
        self.modbus_id = modbus_id
        self.switch_on_state = switch_on_state


@auto_str
class CtaTerra(ConsumerSetup[CtaTerraConfiguration]):
    def __init__(self,
                 name: str = "CTA Optiheat Terra (Modbus TCP)",
                 type: str = "cta_terra",
                 id: int = 0,
                 configuration: Optional[CtaTerraConfiguration] = None,
                 # Register gegen die CTA-Integrationsanleitung OH_CT_Terra_MB_DE (V1.4.0) geprüft.
                 usage: Tuple[ConsumerUsage, ...] = (ConsumerUsage.SUSPENDABLE_ONOFF,
                                                     ConsumerUsage.METER_ONLY),
                 **kwargs) -> None:
        super().__init__(name, type, id, vendor=vendor_descriptor.configuration_factory(
        ).type, configuration=configuration or CtaTerraConfiguration(), usage=usage, **kwargs)
