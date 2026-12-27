"""One BLE operation per thread; only a successful subscription counts as connected."""
import asyncio
import math
from PyQt5.QtCore import QThread, pyqtSignal


MEASUREMENT = "00002a37-0000-1000-8000-00805f9b34fb"
SERVICE = "0000180d-0000-1000-8000-00805f9b34fb"
DEMO = "DEMO:HUAWEI:BAND8"


def parse_bpm(packet):
    if not packet:
        return None
    size = 2 if packet[0] & 1 else 1
    if len(packet) <= size or packet[0] & 6 == 4:  # contact supported but absent
        return None
    bpm = int.from_bytes(packet[1:size+1], "little")
    return bpm or None


class HeartWorker(QThread):
    devices = pyqtSignal(list)
    connected = pyqtSignal()
    reading = pyqtSignal(int)
    error = pyqtSignal(str)

    def __init__(self, address=None):
        super().__init__()
        self.address = address

    def run(self):
        try:
            asyncio.run(self.work())
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.error.emit(str(exc) or "蓝牙操作超时，请检查设备连接。")

    def receive(self, sender, data):
        if not self.isInterruptionRequested():
            self.reading.emit(parse_bpm(data) or 0)

    async def work(self):
        if self.address == DEMO:
            self.connected.emit()
            tick = 0
            while not self.isInterruptionRequested():
                if tick % 10 == 0:
                    self.reading.emit(round(78 + min(tick/4, 55) + 5 * math.sin(tick/16)))
                tick += 1
                await asyncio.sleep(.2)
            return

        from bleak import BleakScanner, BleakClient
        if not self.address:
            found = {}

            def discovered(device, adv):
                name = adv.local_name or device.name
                if name or SERVICE in adv.service_uuids:
                    found[device.address] = (SERVICE in adv.service_uuids, adv.rssi,
                                             name or "心率设备", device.address)

            async with BleakScanner(discovered):
                for _ in range(30):
                    if self.isInterruptionRequested():
                        return
                    await asyncio.sleep(.2)
            self.devices.emit(sorted(found.values(), reverse=True))
        else:
            async with BleakClient(self.address, timeout=10) as client:
                if self.isInterruptionRequested():
                    return
                await client.start_notify(MEASUREMENT, self.receive)
                self.connected.emit()
                while client.is_connected and not self.isInterruptionRequested():
                    await asyncio.sleep(.2)
                if not self.isInterruptionRequested():
                    self.error.emit("心率设备已断开，请重新连接。")
