"""FAISS index for long-term memory; add/list; persist under ~/.jarvis/faiss/."""
import json
import logging
import threading
from typing import Any

from app.config import FAISS_DIR

logger = logging.getLogger(__name__)
_index: Any = None
_meta_path = FAISS_DIR / "meta.jsonl"
_write_lock = threading.Lock()


def _get_index():
    global _index
    if _index is not None:
        return _index
    try:
        import faiss
    except ImportError:
        logger.warning("faiss not available")
        raise
    FAISS_DIR.mkdir(parents=True, exist_ok=True)
    index_path = FAISS_DIR / "index.faiss"
    if index_path.exists():
        _index = faiss.read_index(str(index_path))
    else:
        from app.config import Config
        _index = faiss.IndexFlatL2(Config.embeddings_dim())
    return _index


def _load_meta() -> list[dict]:
    if not _meta_path.exists():
        return []
    out = []
    with open(_meta_path) as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def _append_meta(text: str, idx: int, ts: float | None = None) -> None:
    import time as _time
    FAISS_DIR.mkdir(parents=True, exist_ok=True)
    entry = {"idx": idx, "text": text, "ts": ts or _time.time()}
    with open(_meta_path, "a") as f:
        f.write(json.dumps(entry) + "\n")


def add(text: str, vector: list[float]) -> None:
    import numpy as np
    # Serialize: read-ntotal -> add -> append-meta must be atomic, or concurrent
    # writers assign the same idx and corrupt the id -> metadata mapping.
    with _write_lock:
        idx = _get_index().ntotal
        _get_index().add(np.array([vector], dtype="float32"))
        _append_meta(text, idx)
        index_path = FAISS_DIR / "index.faiss"
        import faiss
        faiss.write_index(_get_index(), str(index_path))


def search(vector: list[float], top_k: int = 5) -> list[dict[str, Any]]:
    import numpy as np
    idx = _get_index()
    if idx.ntotal == 0:
        return []
    distances, indices = idx.search(np.array([vector], dtype="float32"), min(top_k, idx.ntotal))
    meta = _load_meta()
    id_to_meta = {m["idx"]: m for m in meta}
    out = []
    for i in range(indices.shape[1]):
        id_ = int(indices[0, i])
        if id_ < 0:
            continue
        m = id_to_meta.get(id_)
        if m and m.get("text"):
            out.append({
                "text": m["text"],
                "score": float(distances[0, i]),
                "ts": m.get("ts", 0),
            })
    return out
