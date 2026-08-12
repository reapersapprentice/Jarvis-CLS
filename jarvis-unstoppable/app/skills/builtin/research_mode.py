import json
from pathlib import Path

import httpx

from app.config import WORKSPACES_DIR
from app.constants import RiskTier
from app.memory.embeddings import embed_text
from app.skills.base import BaseSkill

WORKSPACES_DIR.mkdir(parents=True, exist_ok=True)
WORKSPACE_FAISS = "workspace_faiss"
WORKSPACE_META = "workspace_meta.jsonl"


def _workspace_path(name: str) -> Path:
    safe = (name or "").strip()
    if not safe or safe.startswith(".") or "/" in safe or "\\" in safe or ".." in safe:
        raise ValueError("invalid workspace name")
    p = WORKSPACES_DIR / safe
    # Resolve symlinks: reject a pre-planted symlink that escapes the base dir.
    if not p.resolve().is_relative_to(WORKSPACES_DIR.resolve()):
        raise ValueError("workspace path escapes base directory")
    return p


def _workspace_faiss_path(name: str) -> Path:
    return _workspace_path(name) / "index.faiss"


def _workspace_meta_path(name: str) -> Path:
    return _workspace_path(name) / "meta.jsonl"


class ResearchModeSkill(BaseSkill):
    name = "research_mode"
    description = "Create workspace, add paper metadata (Semantic Scholar), index, query"
    examples = ["Create workspace X", "Add paper DOI Y", "Query workspace Z"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {"action": "create_workspace|add_paper_metadata|index_workspace|query_workspace", "workspace": "name", "query": "for query", "doi": "for add paper"}
    category = "reasoning"
    async_capable = True

    def execute(self, args: dict) -> dict:
        action = (args.get("action") or "").lower()
        workspace = (args.get("workspace") or "").strip()
        if action == "create_workspace":
            if not workspace:
                return {"error": "workspace name required"}
            p = _workspace_path(workspace)
            p.mkdir(parents=True, exist_ok=True)
            (p / "meta.jsonl").write_text("", encoding="utf-8")
            return {"ok": True, "workspace": workspace}
        if action == "add_paper_metadata":
            if not workspace:
                return {"error": "workspace name required"}
            doi = (args.get("doi") or "").strip()
            if not doi:
                return {"error": "doi required"}
            try:
                r = httpx.get(
                    "https://api.semanticscholar.org/graph/v1/paper/" + doi,
                    params={"fields": "title,abstract,year,authors"},
                    timeout=10,
                )
                r.raise_for_status()
                data = r.json()
                meta_path = _workspace_meta_path(workspace)
                meta_path.parent.mkdir(parents=True, exist_ok=True)
                with open(meta_path, "a") as f:
                    f.write(json.dumps(data) + "\n")
                return {"ok": True, "workspace": workspace, "title": data.get("title")}
            except Exception as e:
                return {"error": str(e)}
        if action == "index_workspace":
            if not workspace:
                return {"error": "workspace name required"}
            p = _workspace_path(workspace)
            if not p.exists():
                return {"error": f"Workspace not found: {workspace}"}
            meta_path = _workspace_meta_path(workspace)
            faiss_path = _workspace_faiss_path(workspace)
            import numpy as np
            try:
                import faiss
            except ImportError:
                return {"error": "faiss not available"}
            index = faiss.IndexFlatL2(384)
            texts = []
            if meta_path.exists():
                with open(meta_path) as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        obj = json.loads(line)
                        t = (obj.get("title") or "") + " " + (obj.get("abstract") or "")
                        if t.strip():
                            texts.append(t)
            if not texts:
                return {"ok": True, "workspace": workspace, "indexed": 0}
            vecs = [embed_text(t) for t in texts]
            index.add(np.array(vecs, dtype="float32"))
            faiss.write_index(index, str(faiss_path))
            (p / "meta_texts.jsonl").write_text(
                "\n".join(json.dumps({"text": t}) for t in texts),
                encoding="utf-8",
            )
            return {"ok": True, "workspace": workspace, "indexed": len(texts)}
        if action == "query_workspace":
            if not workspace:
                return {"error": "workspace name required"}
            query = (args.get("query") or "").strip()
            if not query:
                return {"error": "query required"}
            p = _workspace_path(workspace)
            faiss_path = _workspace_faiss_path(workspace)
            texts_path = p / "meta_texts.jsonl"
            if not faiss_path.exists() or not texts_path.exists():
                return {"error": "workspace not indexed; run index_workspace first"}
            import faiss
            import numpy as np
            search_index = faiss.read_index(str(faiss_path))
            texts = []
            for line in texts_path.read_text().strip().split("\n"):
                line = line.strip()
                if not line:
                    continue
                try:
                    texts.append(json.loads(line)["text"])
                except (json.JSONDecodeError, KeyError, TypeError):
                    continue
            vec = embed_text(query)
            distances, indices = search_index.search(np.array([vec], dtype="float32"), min(5, len(texts)))
            hits = []
            for i in range(indices.shape[1]):
                idx = int(indices[0, i])
                if 0 <= idx < len(texts):
                    hits.append(texts[idx][:500])
            return {"workspace": workspace, "query": query, "hits": hits}
        return {"error": "action must be create_workspace|add_paper_metadata|index_workspace|query_workspace"}
