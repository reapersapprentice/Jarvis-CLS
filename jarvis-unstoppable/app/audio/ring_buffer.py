"""Fixed-size float32 ring buffer for raw PCM."""
import threading
from collections import deque


class RingBuffer:
    def __init__(self, size: int) -> None:
        self._size = size
        self._buf: deque[float] = deque(maxlen=size)
        self._lock = threading.Lock()

    def write(self, data: list[float]) -> None:
        with self._lock:
            for x in data:
                self._buf.append(x)

    def write_chunk(self, chunk: bytes, sample_width: int = 2) -> None:
        import struct
        fmt = "h" if sample_width == 2 else "i"
        step = sample_width
        with self._lock:
            for i in range(0, len(chunk), step):
                if i + step <= len(chunk):
                    sample = struct.unpack_from(fmt, chunk, i)[0]
                    self._buf.append(sample / 32768.0 if sample_width == 2 else sample / (1 << 31))

    def read(self, n: int) -> list[float]:
        with self._lock:
            out = []
            for _ in range(min(n, len(self._buf))):
                if self._buf:
                    out.append(self._buf.popleft())
            return out

    def read_all(self) -> list[float]:
        with self._lock:
            out = list(self._buf)
            self._buf.clear()
            return out

    def clear(self) -> None:
        with self._lock:
            self._buf.clear()

    def __len__(self) -> int:
        return len(self._buf)
