"""Lightweight in-memory BM25 keyword index (pure Python, no dependencies).

Used alongside vector search for hybrid retrieval. Rebuilt per query from the
local FAISS meta corpus (small); swap in a persistent index for large corpora.
Standard Okapi BM25 with k1=1.5, b=0.75 and a non-negative idf variant.
"""
from __future__ import annotations

import math
import re
from collections import Counter

_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall((text or "").lower())


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.docs = [tokenize(d) for d in docs]
        self.N = len(self.docs)
        self.doc_len = [len(d) for d in self.docs]
        self.avgdl = (sum(self.doc_len) / self.N) if self.N else 0.0
        self.freqs = [Counter(d) for d in self.docs]
        df: Counter = Counter()
        for d in self.docs:
            for t in set(d):
                df[t] += 1
        self.idf: dict[str, float] = {
            t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()
        }

    def score(self, query: str, i: int) -> float:
        q = tokenize(query)
        f = self.freqs[i]
        dl = self.doc_len[i]
        s = 0.0
        for t in q:
            tf = f.get(t, 0)
            if not tf:
                continue
            idf = self.idf.get(t, 0.0)
            if self.avgdl:
                denom = tf + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
            else:
                denom = tf + self.k1
            s += idf * (tf * (self.k1 + 1)) / denom
        return s

    def top_n(self, query: str, n: int = 10) -> list[tuple[int, float]]:
        scored = [(i, self.score(query, i)) for i in range(self.N)]
        scored = [x for x in scored if x[1] > 0.0]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:n]
