import asyncio
import logging
import threading
from typing import Dict, Iterable, Optional

from xknx import XKNX
from xknx.core import XknxConnectionState
from xknx.dpt import DPTBinary
from xknx.io import ConnectionConfig, ConnectionType
from xknx.telegram import GroupAddress, Telegram
from xknx.telegram.apci import GroupValueRead, GroupValueResponse, GroupValueWrite

log = logging.getLogger(__name__)
# xknx protokolliert sonst jedes Telegramm des gesamten Busses im Debug-Log
logging.getLogger("xknx").setLevel(logging.WARNING)

RETRY_SECONDS = 5
REFRESH_SECONDS = 60
# Abstand zwischen den Leseanfragen, um den Bus nicht zu überlasten
READ_SPACING_SECONDS = 0.1
WRITE_TIMEOUT_SECONDS = 5


def normalize_address(address: str) -> str:
    """Wirft ValueError bei einer ungültigen Gruppenadresse."""
    try:
        return str(GroupAddress(address))
    except Exception as e:
        raise ValueError(f"Ungültige Gruppenadresse '{address}'.") from e


class KnxTunnel:
    """Hält eine Tunnelverbindung zum KNX/IP-Gateway offen und speichert den zuletzt gemeldeten Zustand der
    Status-Gruppenadressen. Die Verbindung läuft in einem eigenen Thread mit eigener Ereignisschleife."""

    def __init__(self, host: str, port: int, status_addresses: Iterable[str]) -> None:
        self._host = host
        self._port = port
        self._status_addresses = {normalize_address(address) for address in status_addresses}
        self._values: Dict[str, bool] = {}
        self._lock = threading.Lock()
        self._loop = asyncio.new_event_loop()
        self._stopping = asyncio.Event()
        self._xknx: Optional[XKNX] = None
        self._thread = threading.Thread(target=self._run, name=f"knx {host}", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        if self._thread.is_alive():
            self._loop.call_soon_threadsafe(self._stopping.set)
            self._thread.join(timeout=10)

    @property
    def connected(self) -> bool:
        xknx = self._xknx
        return xknx is not None and xknx.connection_manager.state == XknxConnectionState.CONNECTED

    def value(self, address: str) -> Optional[bool]:
        with self._lock:
            return self._values.get(normalize_address(address))

    def request_read(self, addresses: Iterable[str], delay: float = 0) -> None:
        addresses = [normalize_address(address) for address in addresses]
        asyncio.run_coroutine_threadsafe(self._send_reads(addresses, delay), self._loop)

    def write(self, address: str, value: bool) -> None:
        if not self._thread.is_alive():
            raise ValueError(f"Keine Verbindung zum KNX-Gateway {self._host}.")
        telegram = Telegram(destination_address=GroupAddress(address),
                            payload=GroupValueWrite(DPTBinary(1 if value else 0)))
        asyncio.run_coroutine_threadsafe(self._send(telegram), self._loop).result(timeout=WRITE_TIMEOUT_SECONDS)

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main())
        except Exception:
            log.exception(f"KNX-Verbindung zu {self._host} beendet")
        finally:
            self._loop.close()

    async def _main(self) -> None:
        while not self._stopping.is_set():
            xknx = XKNX(connection_config=ConnectionConfig(connection_type=ConnectionType.TUNNELING,
                                                           gateway_ip=self._host, gateway_port=self._port,
                                                           auto_reconnect=True))
            xknx.telegram_queue.register_telegram_received_cb(self._on_telegram)
            try:
                await xknx.start()
            except Exception as e:
                log.warning(f"KNX-Gateway {self._host} nicht erreichbar ({e}), neuer Versuch in {RETRY_SECONDS}s")
                await self._wait(RETRY_SECONDS)
                continue
            self._xknx = xknx
            try:
                while not self._stopping.is_set():
                    await self._send_reads(sorted(self._status_addresses), 0)
                    await self._wait(REFRESH_SECONDS)
            finally:
                await xknx.stop()
                self._xknx = None

    async def _wait(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stopping.wait(), seconds)
        except asyncio.TimeoutError:
            pass

    async def _send(self, telegram: Telegram) -> None:
        if self._xknx is None:
            raise ValueError(f"Keine Verbindung zum KNX-Gateway {self._host}.")
        await self._xknx.telegrams.put(telegram)

    async def _send_reads(self, addresses: Iterable[str], delay: float) -> None:
        if delay:
            await asyncio.sleep(delay)
        for address in addresses:
            if self._xknx is None:
                return
            await self._send(Telegram(destination_address=GroupAddress(address), payload=GroupValueRead()))
            await asyncio.sleep(READ_SPACING_SECONDS)

    def _on_telegram(self, telegram: Telegram) -> None:
        address = str(telegram.destination_address)
        payload = telegram.payload
        if (address in self._status_addresses and isinstance(payload, (GroupValueWrite, GroupValueResponse)) and
                isinstance(payload.value, DPTBinary)):
            with self._lock:
                self._values[address] = bool(payload.value.value)
