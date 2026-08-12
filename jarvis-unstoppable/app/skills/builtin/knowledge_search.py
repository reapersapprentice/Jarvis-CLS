from app.constants import RiskTier
from app.skills.base import BaseSkill


class KnowledgeSearchSkill(BaseSkill):
    name = "knowledge_search"
    description = "Search over local notes and stored knowledge"
    examples = ["Search my notes for X", "What do I know about Y?"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {"query": "search query"}
    category = "memory"
    output_schema = {"required_keys": ["query", "hits"]}
    cacheable = True
    cache_ttl = 10
    async_capable = True

    def execute(self, args: dict) -> dict:
        query = (args.get("query") or "").strip()
        if not query:
            return {"error": "query required"}
        from app.config import Config
        if Config.hybrid_retrieval_enabled():
            from app.memory.retrieval import retrieve_hybrid
            hits = retrieve_hybrid(query, top_k=5)
        else:
            from app.memory.retrieval import retrieve
            hits = retrieve(query, top_k=5)
        return {"query": query, "hits": hits}
