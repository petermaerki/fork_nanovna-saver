#  NanoVNASaver
#
#  A python program to view and export Touchstone data from a NanoVNA
#  Copyright (C) 2019, 2020  Rune B. Broberg
#  Copyright (C) 2020,2021 NanoVNA-Saver Authors
#
#  This program is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program.  If not, see <https://www.gnu.org/licenses/>.
import logging
import platform
from struct import pack, unpack_from
from time import sleep

from ..utils import Version
from ..vna_resonance.serial_log import SERIAL_LOG
from .Serial import Interface
from .VNA import VNA

if platform.system() != "Windows":
    import tty

logger = logging.getLogger(__name__)

_CMD_NOP = 0x00
_CMD_INDICATE = 0x0D
_CMD_READ = 0x10
_CMD_READ2 = 0x11
_CMD_READ4 = 0x12
_CMD_READFIFO = 0x18
_CMD_WRITE = 0x20
_CMD_WRITE2 = 0x21
_CMD_WRITE4 = 0x22
_CMD_WRITE8 = 0x23
_CMD_WRITEFIFO = 0x28

_ADDR_SWEEP_START = 0x00
_ADDR_SWEEP_STEP = 0x10
_ADDR_SWEEP_POINTS = 0x20
_ADDR_SWEEP_VALS_PER_FREQ = 0x22
_ADDR_RAW_SAMPLES_MODE = 0x26
_ADDR_VALUES_FIFO = 0x30
_ADDR_DEVICE_VARIANT = 0xF0
_ADDR_PROTOCOL_VERSION = 0xF1
_ADDR_HARDWARE_REVISION = 0xF2
_ADDR_FW_MAJOR = 0xF3
_ADDR_FW_MINOR = 0xF4

# Timing investigation (2026-11): with WRITE_SLEEP=0.05 (original), each segment
# cost ~200ms of fixed sleep overhead (3×50ms in readValues + 50ms in
# _updateSweep), leaving only ~40ms for the actual 11-point measurement at
# 1 kHz bandwidth. For 9 segments×11 pts this added 9×200ms = 1800ms of pure
# waiting vs ~1100ms for 1 segment×101 pts.
#
# Findings:
#   RESET_SLEEP 10ms – after the 8-zero-byte protocol reset; firmware needs
#                      this for sync. 5ms caused inconsistent response times.
#   WRITE_SLEEP  5ms – for register writes (clear FIFO, _updateSweep writes).
#   read() before READFIFO is a blocking call, so the sleep before it is
#   almost redundant; WRITE_SLEEP (5ms) is kept as a minimum USB dispatch gap.
#
# Result: per-segment overhead dropped from ~200ms to ~16ms.
# Toggled at runtime via the fast_vna checkbox (default on).
WRITE_SLEEP = 0.005
RESET_SLEEP = 0.01
_WRITE_SLEEP_SAFE = 0.05
_RESET_SLEEP_SAFE = 0.05
_MAX_FIFO_SWEEPS = 3

_ADF4350_TXPOWER_DESC_MAP = {
    0: "9dB attenuation",
    1: "6dB attenuation",
    2: "3dB attenuation",
    3: "Maximum",
}
_ADF4350_TXPOWER_DESC_REV_MAP = {
    value: key for key, value in _ADF4350_TXPOWER_DESC_MAP.items()
}


class NanoVNA_V2(VNA):
    name = "NanoVNA-V2"
    valid_datapoints: tuple[int, ...] = (
        101,
        11,
        51,
        201,
        301,
        501,
        1023,
    )
    screenwidth = 320
    screenheight = 240

    def __init__(self, iface: Interface):
        super().__init__(iface)
        self._write_sleep = WRITE_SLEEP
        self._reset_sleep = RESET_SLEEP

        if platform.system() != "Windows":
            tty.setraw(self.serial.fd or 0)

        # reset protocol to known state
        SERIAL_LOG.comment("Reset NanoVNA-V2 protocol state")
        with self.serial.lock:
            self.serial.write(pack("<Q", 0))
            sleep(self._reset_sleep)

        # firmware major version of 0xff indicates dfu mode
        if self.version.major == 0xFF:
            raise IOError("Device is in DFU mode")

        if "S21 hack" in self.features:
            self.valid_datapoints: tuple[int, ...] = (
                101,
                11,
                51,
                201,
                301,
                501,
                1021,
            )

        self.sweepStartHz = 200e6
        self.sweepStepHz = 1e6

        self._sweepdata: list[tuple[complex, complex]] = []
        SERIAL_LOG.comment("Configure the initial sweep registers")
        self._updateSweep()

    def getCalibration(self) -> str:
        return "Unknown"

    def init_features(self) -> None:
        self.features.add("Customizable data points")
        # TODO: more than one dp per freq
        self.features.add("Multi data points")
        self.board_revision = self.read_board_revision()
        if self.board_revision >= Version.parse("2.0.4"):
            self.sweep_max_freq_hz = 4400e6
        else:
            self.sweep_max_freq_hz = 3000e6
        if self.version <= Version.parse("1.0.1"):
            logger.debug("Hack for s21 oddity in first sweeppoint")
            self.features.add("S21 hack")
        if self.version >= Version.parse("1.0.2"):
            self.features.update({"Set TX power partial", "Set Average"})
            # Can only set ADF4350 power, i.e. for >= 140MHz
            self.txPowerRanges = [
                (
                    (140e6, self.sweep_max_freq_hz),
                    [
                        _ADF4350_TXPOWER_DESC_MAP[value]
                        for value in (3, 2, 1, 0)
                    ],
                ),
            ]

    def readFirmware(self) -> str:
        result = f"HW: {self.read_board_revision()}\nFW: {self.version}"
        logger.debug("readFirmware: %s", result)
        return result

    def read_frequencies(self) -> list[int]:
        return [
            int(self.sweepStartHz + i * self.sweepStepHz)
            for i in range(self.datapoints)
        ]

    def _read_pointstoread(self, pointstoread, arr) -> set[int]:
        freq_index = -1
        indices = set()

        for i in range(pointstoread):
            (
                fwd_real,
                fwd_imag,
                rev0_real,
                rev0_imag,
                rev1_real,
                rev1_imag,
                freq_index,
            ) = unpack_from("<iiiiiihxxxxxx", arr, i * 32)
            fwd = complex(fwd_real, fwd_imag)
            refl = complex(rev0_real, rev0_imag)
            thru = complex(rev1_real, rev1_imag)
            if i == 0:
                logger.debug("Freq index from: %i", freq_index)
            if not 0 <= freq_index < len(self._sweepdata):
                raise ValueError(f"Invalid VNA frequency index: {freq_index}")
            self._sweepdata[freq_index] = (refl / fwd, thru / fwd)
            indices.add(freq_index)

        logger.debug("Freq index to: %i", freq_index)
        return indices

    def readValues(self, value) -> list[complex]:
        """Return a complete indexed sweep, retrying missing FIFO records."""
        # Actually grab the data only when requesting channel 0.
        # The hardware will return all channels which we will store.
        if value == "data 0":
            s21hack = 1 if "S21 hack" in self.features else 0
            # reset protocol to known state
            with self.serial.lock:
                timeout = self.serial.timeout
                success = False
                try:
                    self.serial.write(pack("<Q", 0))
                    sleep(self._reset_sleep)
                    self.serial.write(
                        pack("<BBB", _CMD_WRITE, _ADDR_VALUES_FIFO, 0)
                    )
                    sleep(self._write_sleep)
                    total = self.datapoints + s21hack
                    self._sweepdata = [(complex(), complex())] * total
                    seen: set[int] = set()
                    # The FIFO may wrap or skip indices, even when it returns
                    # the requested number of records.
                    self.serial.timeout = min(total, 255) * 0.035 + 0.1
                    for _ in range(_MAX_FIFO_SWEEPS):
                        pointstodo = total
                        while len(seen) < total and pointstodo:
                            logger.info("reading values")
                            pointstoread = min(255, pointstodo)
                            self.serial.write(
                                pack(
                                    "<BBB", _CMD_READFIFO, _ADDR_VALUES_FIFO,
                                    pointstoread,
                                )
                            )
                            sleep(self._write_sleep)
                            nBytes = pointstoread * 32
                            arr = self.serial.read(nBytes)
                            if nBytes != len(arr):
                                logger.warning(
                                    "expected %d bytes, got %d", nBytes, len(arr)
                                )
                                if nBytes > len(arr):
                                    arr += self.serial.read(nBytes - len(arr))
                            if nBytes != len(arr):
                                return []
                            seen.update(self._read_pointstoread(pointstoread, arr))
                            pointstodo -= pointstoread
                        if len(seen) == total:
                            break
                    if len(seen) != total:
                        logger.warning(
                            "VNA sweep missing %d of %d frequency indices",
                            total - len(seen), total,
                        )
                        return []
                    if s21hack:
                        self._sweepdata = self._sweepdata[1:]
                    success = True
                finally:
                    self.serial.timeout = timeout
                    if not success:
                        self._sweepdata = []

        idx = 1 if value == "data 1" else 0
        return [x[idx] for x in self._sweepdata]

    def resetSweep(self, start: int, stop: int):
        self.setSweep(start, stop)

    def _read_version(self, cmd_0: int, cmd_1: int) -> Version:
        cmd = pack("<BBBB", _CMD_READ, cmd_0, _CMD_READ, cmd_1)
        with self.serial.lock:
            self.serial.write(cmd)
            # sleep(WRITE_SLEEP)
            sleep(2.0)  # could fix bug #585 but shoud be done
            # in a more predictive way
            resp = self.serial.read(2)
        if len(resp) != 2:
            logger.error("Timeout reading version registers. Got: %s", resp)
            raise IOError("Timeout reading version registers")
        return Version.build(resp[0], 0, resp[1])

    def read_fw_version(self) -> Version:
        result = self._read_version(_ADDR_FW_MAJOR, _ADDR_FW_MINOR)
        logger.debug("Firmware Version: %s", result)
        return result

    def read_board_revision(self) -> Version:
        result = self._read_version(
            _ADDR_DEVICE_VARIANT, _ADDR_HARDWARE_REVISION
        )
        logger.debug("read_board_revision: %s", result)
        return result

    def setSweep(self, start, stop):
        step = (stop - start) / (self.datapoints - 1)
        if start == self.sweepStartHz and step == self.sweepStepHz:
            return
        self.sweepStartHz = start
        self.sweepStepHz = step
        logger.info(
            "NanoVNAV2: set sweep start %d step %d",
            self.sweepStartHz,
            self.sweepStepHz,
        )
        self._updateSweep()
        return

    def _updateSweep(self):
        s21hack = "S21 hack" in self.features
        cmd = pack(
            "<BBQ",
            _CMD_WRITE8,
            _ADDR_SWEEP_START,
            max(50000, int(self.sweepStartHz - (self.sweepStepHz * s21hack))),
        )
        cmd += pack(
            "<BBQ", _CMD_WRITE8, _ADDR_SWEEP_STEP, int(self.sweepStepHz)
        )
        cmd += pack(
            "<BBH", _CMD_WRITE2, _ADDR_SWEEP_POINTS, self.datapoints + s21hack
        )
        cmd += pack("<BBH", _CMD_WRITE2, _ADDR_SWEEP_VALS_PER_FREQ, 1)
        with self.serial.lock:
            self.serial.write(cmd)
            sleep(self._write_sleep)

    def set_fast_mode(self, fast: bool) -> None:
        self._write_sleep = WRITE_SLEEP if fast else _WRITE_SLEEP_SAFE
        self._reset_sleep = RESET_SLEEP if fast else _RESET_SLEEP_SAFE

    def setTXPower(self, freq_range, power_desc):
        if freq_range[0] != 140e6:
            raise ValueError("Invalid TX power frequency range")
        # 140MHz..max => ADF4350
        self._set_register(0x42, _ADF4350_TXPOWER_DESC_REV_MAP[power_desc], 1)

    def _set_register(self, addr, value, size):
        packet = b""
        if size == 1:
            packet = pack("<BBB", _CMD_WRITE, addr, value)
        elif size == 2:
            packet = pack("<BBH", _CMD_WRITE2, addr, value)
        elif size == 4:
            packet = pack("<BBI", _CMD_WRITE4, addr, value)
        elif size == 8:
            packet = pack("<BBQ", _CMD_WRITE8, addr, value)
        self.serial.write(packet)
        logger.debug("set register %02x (size %d) to %x", addr, size, value)
