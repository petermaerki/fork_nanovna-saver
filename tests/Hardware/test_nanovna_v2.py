from struct import pack
from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from NanoVNASaver.Hardware import NanoVNA_V2 as v2_module
from NanoVNASaver.Hardware.NanoVNA_V2 import NanoVNA_V2


def _records(indices):
    return b"".join(
        pack("<iiiiiihxxxxxx", 100, 0, index * 10, 0, 0, index * 5, index)
        for index in indices
    )


@pytest.fixture
def vna(monkeypatch):
    monkeypatch.setattr(v2_module, "sleep", lambda _: None)
    device = NanoVNA_V2.__new__(NanoVNA_V2)
    device.serial = SimpleNamespace(
        lock=RLock(), timeout=0.25, write=Mock(), read=Mock()
    )
    device.features = set()
    device.datapoints = 5
    device._write_sleep = 0.05
    device._reset_sleep = 0.05
    device._sweepdata = []
    return device


@pytest.mark.parametrize("fast", [False, True])
def test_read_values_fills_missing_indices_from_later_fifo_records(vna, fast):
    vna.set_fast_mode(fast)
    vna.serial.read.side_effect = [
        _records([0, 1, 2, 0, 1]),
        _records([2, 3, 4, 0, 1]),
    ]

    s11 = vna.readValues("data 0")

    assert s11 == [0j, 0.1 + 0j, 0.2 + 0j, 0.3 + 0j, 0.4 + 0j]
    assert vna.readValues("data 1") == [0j, 0.05j, 0.1j, 0.15j, 0.2j]
    assert vna.serial.read.call_count == 2
    assert vna.serial.timeout == 0.25


def test_read_values_handles_multiple_fifo_chunks_and_s21_hack(vna):
    vna.datapoints = 300
    vna.features.add("S21 hack")
    vna.serial.read.side_effect = [
        _records(range(255)), _records(range(255, 301)),
    ]

    s11 = vna.readValues("data 0")

    assert len(s11) == 300
    assert s11[0] == 0.1
    assert s11[-1] == 30
    assert vna.readValues("data 1")[-1] == 15j
    assert [call.args[0] for call in vna.serial.read.call_args_list] == [
        255 * 32, 46 * 32,
    ]


def test_read_values_rejects_repeatedly_missing_indices(vna, caplog):
    vna.serial.read.return_value = _records([0, 1, 2, 0, 1])

    assert vna.readValues("data 0") == []
    assert vna.readValues("data 1") == []
    assert vna.serial.read.call_count <= 3
    assert vna.serial.timeout == 0.25
    assert "missing" in caplog.text.lower()


@pytest.mark.parametrize("index", [-1, 5])
def test_read_values_rejects_invalid_frequency_index(vna, index):
    vna.serial.read.return_value = _records([0, 1, 2, 3, index])

    with pytest.raises(ValueError, match="frequency index"):
        vna.readValues("data 0")
    assert vna.readValues("data 1") == []
    assert vna.serial.timeout == 0.25


def test_read_values_restores_timeout_and_discards_data_on_short_read(vna):
    vna.serial.read.return_value = b""

    assert vna.readValues("data 0") == []
    assert vna.readValues("data 1") == []
    assert vna.serial.timeout == 0.25
