import io
import os
import threading

import numpy as np
from numpy.lib import format as npy_format


class SyncDataWriter:
    """Writes int8 samples to a .npy file while they are being collected.

    append() only touches memory, so it is safe to call from the camera callback.
    A background thread writes to disk every `interval` seconds. The samples are
    written before the length in the header, so the file can be read with np.load()
    at any time, including after a crash.
    """

    def __init__(self, path: str, interval: float = 5.0):
        self._path = path
        self._interval = interval
        self._pending = bytearray()
        self._pending_lock = threading.Lock()
        self._written = 0       # samples known to be on disk
        self._stop_event = threading.Event()

        header = self._header(0)
        self._header_size = len(header)
        self._fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o664)
        try:
            self._write_at(header, 0)
        except OSError:
            os.close(self._fd)
            raise

        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    @staticmethod
    def _header(count: int) -> bytes:
        # numpy pads the header so that its size does not change as the array grows
        buf = io.BytesIO()
        npy_format.write_array_header_1_0(
            buf, {'descr': npy_format.dtype_to_descr(np.dtype(np.int8)), 'fortran_order': False, 'shape': (count,)})
        return buf.getvalue()

    def _write_at(self, data: bytes, offset: int) -> None:
        view = memoryview(data)
        while view:
            n = os.pwrite(self._fd, view, offset)
            view = view[n:]
            offset += n
        os.fsync(self._fd)

    def append(self, value: int) -> None:
        with self._pending_lock:
            self._pending.append(value)

    def _flush(self) -> None:
        with self._pending_lock:
            data = bytes(self._pending)
        if not data:
            return
        header = self._header(self._written + len(data))
        if len(header) != self._header_size:
            raise RuntimeError("npy header size changed")
        self._write_at(data, self._header_size + self._written)
        self._write_at(header, 0)
        # Only drop samples once they are on disk. If a write failed, the next
        # flush writes them again at the same place.
        self._written += len(data)
        with self._pending_lock:
            del self._pending[:len(data)]

    def _run(self) -> None:
        while not self._stop_event.wait(self._interval):
            try:
                self._flush()
            except OSError as e:
                print("Error writing sync data to {:s}, will retry: {}".format(self._path, e))

    def close(self) -> None:
        """Write any remaining samples and close the file. Raises if they can't be written."""
        self._stop_event.set()
        self._thread.join()
        try:
            self._flush()
        finally:
            os.close(self._fd)
