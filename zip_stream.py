import os
import time
import zipfile


class _Output:
    """Collects what ZipFile writes until it is sent. Has no seek or tell, so ZipFile streams."""

    def __init__(self):
        self._chunks = []

    def write(self, data) -> int:
        self._chunks.append(bytes(data))
        return len(data)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        data = b"".join(self._chunks)
        self._chunks.clear()
        return data


def zip_stream(files, chunk_size: int = 1024 * 1024):
    """Yield a zip file in pieces, holding only about one chunk in memory.

    files is a list of (name in zip, file opened for binary reading). Nothing is
    compressed, because MJPEG barely shrinks.
    """
    output = _Output()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_STORED) as archive:
        for name, source in files:
            modified = time.localtime(os.fstat(source.fileno()).st_mtime)[:6]
            info = zipfile.ZipInfo(name, max(modified, (1980, 1, 1, 0, 0, 0)))   # zip can't store earlier dates
            info.external_attr = 0o644 << 16
            # zip64 allows files over 4 GB
            with archive.open(info, "w", force_zip64=True) as target:
                while chunk := source.read(chunk_size):
                    target.write(chunk)
                    yield output.take()
    yield output.take()
