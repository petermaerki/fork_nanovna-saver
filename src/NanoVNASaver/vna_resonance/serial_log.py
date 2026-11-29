"""Log binary serial traffic for VNA communication debugging."""

from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import TextIO

DIRECTORY_OF_THIS_FILE = Path(__file__).parent


class SerialLog:
    def __init__(self) -> None:
        self._lock = Lock()
        log_dir = DIRECTORY_OF_THIS_FILE / "serial_log"
        log_dir.mkdir(parents=True, exist_ok=True)
        filename = datetime.now().strftime("%Y%m%d_%H%M%S_%f.txt")
        self._file: TextIO = (log_dir / filename).open("x", encoding="utf-8")

    def _write(self, kind: str, message: str) -> None:
        with self._lock:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            self._file.write(f"{timestamp} {kind} {message}\n")
            self._file.flush()

    def rx(self, payload: bytes) -> None:
        if payload:
            self._write("rx", payload.hex(" ").upper())

    def tx(self, payload: bytes) -> None:
        if payload:
            self._write("tx", payload.hex(" ").upper())

    def comment(self, msg: str) -> None:
        safe_msg = msg.replace("\r", "\\r").replace("\n", "\\n")
        self._write("comment", safe_msg)

    def flush(self) -> None:
        with self._lock:
            self._file.flush()


SERIAL_LOG = SerialLog()
