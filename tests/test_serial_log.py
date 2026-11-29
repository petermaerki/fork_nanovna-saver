import re
from unittest.mock import Mock

import serial

from NanoVNASaver.Hardware import Serial as hardware_serial
from NanoVNASaver.vna_resonance import serial_log


def test_serial_log_writes_timestamped_hex_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(serial_log, "DIRECTORY_OF_THIS_FILE", tmp_path)
    log = serial_log.SerialLog()

    log.rx(b"\x02\x06\xf8\xff")
    log.tx(b"\x01\x02")
    log.comment("Start Scan 55")

    log_file = next((tmp_path / "serial_log").glob("*.txt"))
    lines = log_file.read_text(encoding="utf-8").splitlines()
    timestamp = r"\d{8}_\d{6}_\d{6}"
    assert re.fullmatch(timestamp + r" rx 02 06 F8 FF", lines[0])
    assert re.fullmatch(timestamp + r" tx 01 02", lines[1])
    assert re.fullmatch(timestamp + r" comment Start Scan 55", lines[2])


def test_interface_logs_bytes_read_and_written(monkeypatch):
    monkeypatch.setattr(serial.Serial, "read", lambda self, size=1: b"\x01\x02")
    monkeypatch.setattr(serial.Serial, "write", lambda self, data: 1)
    log = Mock()
    monkeypatch.setattr(hardware_serial, "SERIAL_LOG", log)
    interface = hardware_serial.Interface("serial", "test")

    assert interface.read(2) == b"\x01\x02"
    assert interface.write(b"\x03\x04") == 1

    log.rx.assert_called_once_with(b"\x01\x02")
    log.tx.assert_called_once_with(b"\x03")
