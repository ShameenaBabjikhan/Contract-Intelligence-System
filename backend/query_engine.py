import google.generativeai as genai
import json
import re
import numpy as np
import time


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    na = np.linalg.norm(a)
    nb = np.linalg.norm(b)
    if na == 0 or nb == 0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


class ContractQueryEngine:

    def __init__(self, api_key: str, db):
        genai.configure(api_key=api_key)
        self.model = genai.GenerativeModel("gemini-2.5-flash")
        self.db    = db

    # ── QUERY CLASSIFICATION ──────────────────────────────────────────────────

    def classify_query(self, q: str) -> str:
        q = q.lower()
        if any(w in q for w in ["compare", "which", "between", "vs", "better", "worse", "rank"]):
            return "comparative"
        if any(w in q for w in ["missing", "absent", "lack", "without", "no clause"]):
            return "absence"
        if any(w in q for w in ["does", "is there", "has", "include", "contain", "exist"]):
            return "presence"
        return "extraction"

    # ── EMBEDDING ─────────────────────────────────────────────────────────────

    def embed_query(self, query: str) -> np.ndarray:
        try:
            result = genai.embed_content(
                model="models/text-embedding-004",
                content=query[:2000],
            )
            return np.array(result["embedding"], dtype=np.float32)
        except Exception:
            return np.zeros(768, dtype=np.float32)

    # ── RAG RETRIEVAL ─────────────────────────────────────────────────────────

    def retrieve_relevant_chunks(
        self, query: str, contract: dict, top_k: int = 4
    ) -> list[dict]:
        chunks     = contract.get("chunks", [])
        embeddings = contract.get("embeddings", [])

        if not chunks:
            return []

        # Keyword-only fallback when no embeddings stored
        if not embeddings or len(embeddings) != len(chunks):
            kw = set(query.lower().split())
            scored = []
            for c in chunks:
                score = sum(1 for k in kw if k in c["text"].lower())
                scored.append((score, c))
            scored.sort(key=lambda x: x[0], reverse=True)
            return [c for _, c in scored[:top_k]]

        # Vector similarity + keyword boost (hybrid)
        q_emb     = self.embed_query(query)
        emb_array = np.array(embeddings, dtype=np.float32)
        kw        = set(query.lower().split())

        scores = []
        for i, emb in enumerate(emb_array):
            sim   = cosine_similarity(q_emb, emb)
            bonus = sum(0.05 for k in kw if k in chunks[i]["text"].lower())
            scores.append((sim + bonus, i))

        scores.sort(key=lambda x: x[0], reverse=True)
        return [chunks[idx] for _, idx in scores[:top_k] if idx < len(chunks)]

    # ── CONTEXT BUILDER ───────────────────────────────────────────────────────

    def _build_rag_context(self, contracts: list[dict], question: str) -> str:
        parts = []
        for c in contracts:
            lines = [f"CONTRACT: {c.get('filename', 'Unknown')} (ID: {c['_id']})"]

            # Structured fields
            for field, val in (c.get("fields") or {}).items():
                if not isinstance(val, dict):
                    continue
                v    = val.get("value",       "Not Found")
                src  = val.get("source_text", "")
                pg   = val.get("page_number")
                conf = val.get("confidence",  0)
                line = f"  {field}: {v}"
                if src:
                    line += f' [src: "{src[:80]}", pg {pg}, conf {conf:.2f}]'
                lines.append(line)

            # Risk summary
            risk = c.get("risk") or {}
            if risk:
                lines.append(
                    f"  RISK_LEVEL: {risk.get('risk_level')} ({risk.get('risk_percent')}%)"
                )
                if risk.get("issues"):
                    lines.append(f"  RISK_ISSUES: {', '.join(risk['issues'])}")

            # RAG: top relevant text chunks
            top_chunks = self.retrieve_relevant_chunks(question, c, top_k=3)
            if top_chunks:
                lines.append("  RELEVANT_SNIPPETS:")
                for ch in top_chunks:
                    lines.append(f"    [pg {ch['page_number']}] {ch['text'][:400]}")

            parts.append("\n".join(lines))

        sep = "\n" + ("─" * 60) + "\n"
        return sep.join(parts)

    # ── ANSWER ────────────────────────────────────────────────────────────────

    def answer(self, question: str, contract_ids: list[str]) -> dict:
        start     = time.time()
        contracts = self.db.get_contracts_by_ids(contract_ids)

        if not contracts:
            return {
                "answer":       "No contracts found in the database.",
                "evidence":     [],
                "query_type":   "unknown",
                "confidence":   0,
                "contracts_analyzed": 0,
                "response_time_ms":   0,
            }

        query_type = self.classify_query(question)
        context    = self._build_rag_context(contracts, question)

        suggestions = [
            "Does any contract include a non-compete clause?",
            "Which contract has the longest notice period?",
            "Which contract is riskier in terms of liability?",
            "List all governing law jurisdictions across contracts",
            "Which contracts are missing audit rights?",
            "Compare payment terms across all contracts",
        ]

        prompt = f"""You are an expert legal analyst AI.

You have structured data and relevant text snippets from {len(contracts)} contract(s).
Pre-classified query type: {query_type}

USER QUESTION: {question}

CONTRACT DATA:
{context}

Instructions:
1. Use the pre-classified query type: "{query_type}"
2. Answer fully using ONLY the provided contract data. Never hallucinate.
3. For each claim, cite the contract filename, field, source text, and page number.
4. Explicitly state if information is absent or unclear.
5. For comparative queries, rank all contracts with clear reasoning.
6. Include a brief risk assessment when relevant.

Return ONLY a valid JSON object (no markdown fences):
{{
  "query_type": "{query_type}",
  "answer": "your detailed answer here",
  "confidence": 0.0,
  "evidence": [
    {{
      "contract_filename": "",
      "contract_id": "",
      "field": "",
      "value": "",
      "source_text": "",
      "page_number": null
    }}
  ],
  "risk_summary": "brief risk assessment if applicable or null",
  "follow_up_suggestions": []
}}
"""

        try:
            response = self.model.generate_content(prompt)
            raw      = response.text.strip()
            raw      = re.sub(r"^```json|^```|```$", "", raw, flags=re.MULTILINE).strip()
            result   = json.loads(raw)
        except Exception as e:
            result = {
                "query_type":         query_type,
                "answer":             f"Could not parse AI response: {str(e)}",
                "evidence":           [],
                "confidence":         0,
                "risk_summary":       None,
                "follow_up_suggestions": suggestions[:3],
            }

        result["contracts_analyzed"]    = len(contracts)
        result["response_time_ms"]      = round((time.time() - start) * 1000)
        result.setdefault("follow_up_suggestions", suggestions[:3])
        return result
