import pdfplumber
import google.generativeai as genai
import json
import re
import time
import hashlib
import numpy as np


class ContractExtractor:

    FIELDS = [
        "contract_type",
        "governing_law",
        "audit_rights",
        "non_compete",
        "non_solicitation",
        "jurisdiction",
        "payment_terms",
        "notice_period",
        "liability_caps",
        "effective_date",
        "termination_clause",
        "parties",
        "confidentiality",
        "dispute_resolution",
        "intellectual_property",
    ]

    RISK_WEIGHTS = {
        "termination_clause":  3,
        "liability_caps":      3,
        "non_compete":         2,
        "audit_rights":        2,
        "governing_law":       1,
        "notice_period":       1,
        "payment_terms":       2,
        "confidentiality":     2,
        "dispute_resolution":  1,
        "intellectual_property": 1,
    }

    def __init__(self, api_key: str):
        genai.configure(api_key=api_key)
        self.model = genai.GenerativeModel("gemini-2.5-flash")

    # ── HASH ─────────────────────────────────────────────────────────────────

    def compute_hash(self, filepath: str) -> str:
        h = hashlib.sha256()
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()

    # ── TEXT EXTRACTION ──────────────────────────────────────────────────────

    def extract_text_with_pages(self, pdf_path: str) -> list[dict]:
        pages = []
        with pdfplumber.open(pdf_path) as pdf:
            for i, page in enumerate(pdf.pages):
                text = page.extract_text() or ""
                text = re.sub(r'\s+', ' ', text).strip()
                if text:
                    pages.append({"page_number": i + 1, "text": text})
        return pages

    # ── SEMANTIC CHUNKING ─────────────────────────────────────────────────────

    def semantic_chunk(self, pages: list[dict], target_size: int = 900) -> list[dict]:
        """Sentence-aware chunking with overlap for context continuity."""
        chunks   = []
        prev_end = ""   # last sentence of previous chunk for overlap

        for page in pages:
            text      = page["text"]
            sentences = re.split(r'(?<=[.!?])\s+', text)
            current   = prev_end  # carry over for overlap

            for sent in sentences:
                sent = sent.strip()
                if not sent:
                    continue
                if len(current) + len(sent) < target_size:
                    current += " " + sent
                else:
                    if current.strip() and len(current.strip()) > 60:
                        chunks.append({
                            "text":        current.strip(),
                            "page_number": page["page_number"],
                        })
                    # overlap: keep last sentence as lead for next chunk
                    prev_end = sent
                    current  = sent

            if current.strip() and len(current.strip()) > 60:
                chunks.append({
                    "text":        current.strip(),
                    "page_number": page["page_number"],
                })
                # carry last sentence for page boundary overlap
                sentences_in_current = re.split(r'(?<=[.!?])\s+', current.strip())
                prev_end = sentences_in_current[-1] if sentences_in_current else ""

        return chunks

    # ── EMBEDDINGS ────────────────────────────────────────────────────────────

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        embeddings = []
        for text in texts:
            try:
                result = genai.embed_content(
                    model="models/text-embedding-004",
                    content=text[:2000],
                )
                embeddings.append(result["embedding"])
            except Exception:
                embeddings.append([0.0] * 768)
            time.sleep(0.1)   # gentle rate control
        return np.array(embeddings, dtype=np.float32)

    def embed_query(self, query: str) -> np.ndarray:
        try:
            result = genai.embed_content(
                model="models/text-embedding-004",
                content=query[:2000],
            )
            return np.array(result["embedding"], dtype=np.float32)
        except Exception:
            return np.zeros(768, dtype=np.float32)

    # ── BATCH EXTRACTION ──────────────────────────────────────────────────────

    def _build_batch_prompt(self, chunks: list[dict]) -> str:
        fields_list   = ", ".join(self.FIELDS)
        context_parts = [f"[Page {c['page_number']}]: {c['text']}" for c in chunks]
        combined      = "\n\n".join(context_parts)

        return f"""You are a legal contract AI. Extract the following fields from this contract text.

Fields to extract: {fields_list}

For each field found, return a JSON object with:
- "value": the extracted value (string)
- "source_text": the exact sentence or phrase containing this information
- "confidence": a float from 0 to 1
- "page_number": the page number where found

If a field is not present in this text, omit it entirely.

IMPORTANT: Return ONLY a valid JSON object. No markdown fences, no explanation.

Contract text:
{combined[:6000]}
"""

    def extract_batch(self, chunks: list[dict]) -> dict:
        prompt = self._build_batch_prompt(chunks)
        try:
            response = self.model.generate_content(prompt)
            raw = response.text.strip()
            raw = re.sub(r"^```json|^```|```$", "", raw, flags=re.MULTILINE).strip()
            data = json.loads(raw)
            # Ensure each field has a page_number
            for key in data:
                if isinstance(data[key], dict):
                    data[key].setdefault("page_number", chunks[0]["page_number"])
            return data
        except Exception:
            return {}

    # ── MERGE RESULTS ─────────────────────────────────────────────────────────

    def merge_results(self, results: list[dict]) -> dict:
        """Keep highest-confidence value per field across all batch results."""
        merged = {}
        for res in results:
            for key, val in res.items():
                if not isinstance(val, dict):
                    continue
                if key not in merged:
                    merged[key] = val
                else:
                    existing_conf = merged[key].get("confidence", 0)
                    new_conf      = val.get("confidence", 0)
                    existing_miss = merged[key].get("value", "").lower() in (
                        "", "not found", "n/a", "none"
                    )
                    if existing_miss or new_conf > existing_conf:
                        merged[key] = val
        return merged

    # ── RISK SCORING ──────────────────────────────────────────────────────────

    def calculate_risk(self, fields: dict) -> dict:
        score     = 0
        issues    = []
        max_score = sum(self.RISK_WEIGHTS.values())

        for field, weight in self.RISK_WEIGHTS.items():
            val = fields.get(field, {})
            if isinstance(val, dict):
                v = val.get("value", "").lower()
                if v in ("", "not found", "n/a", "none"):
                    score += weight
                    issues.append(f"Missing {field.replace('_', ' ')}")
                elif val.get("confidence", 1) < 0.4:
                    score += weight // 2
                    issues.append(f"Uncertain {field.replace('_', ' ')}")

        pct   = (score / max_score) * 100 if max_score else 0
        level = "HIGH" if pct >= 50 else "MEDIUM" if pct >= 25 else "LOW"

        return {
            "risk_score":   round(score, 1),
            "risk_max":     max_score,
            "risk_percent": round(pct, 1),
            "risk_level":   level,
            "issues":       issues,
        }

    # ── REQUERY MISSING ───────────────────────────────────────────────────────

    def requery_missing(self, final: dict, full_text: str) -> dict:
        missing = [
            f for f in self.FIELDS
            if f not in final
            or str(final[f].get("value", "")).lower()
            in ("", "not found", "n/a", "none")
        ]
        if not missing:
            return final

        fields_str = ", ".join(missing)
        prompt = f"""You are a legal AI. Extract ONLY these fields: {fields_str}

Return ONLY a valid JSON object. For each field:
- "value": extracted value or "Not Found"
- "source_text": exact text or ""
- "confidence": 0 to 1
- "page_number": best guess or 1

Contract text (first 6000 chars):
{full_text[:6000]}
"""
        try:
            response = self.model.generate_content(prompt)
            raw  = response.text.strip()
            raw  = re.sub(r"^```json|^```|```$", "", raw, flags=re.MULTILINE).strip()
            data = json.loads(raw)
            for key, val in data.items():
                if isinstance(val, dict) and key not in final:
                    final[key] = val
        except Exception:
            pass

        # Fill any still-missing fields with defaults
        for f in self.FIELDS:
            if f not in final:
                final[f] = {
                    "value":       "Not Found",
                    "source_text": "",
                    "confidence":  0.0,
                    "page_number": None,
                }
        return final

    # ── NORMALIZE ─────────────────────────────────────────────────────────────

    def normalize(self, data: dict) -> dict:
        period_map = {
            "thirty":       "30 days",
            "thirty (30)":  "30 days",
            "sixty":        "60 days",
            "sixty (60)":   "60 days",
            "ninety":       "90 days",
            "ninety (90)":  "90 days",
            "fifteen":      "15 days",
            "seven":        "7 days",
        }
        if "notice_period" in data and isinstance(data["notice_period"], dict):
            val = data["notice_period"].get("value", "").lower()
            for word, normalized in period_map.items():
                if word in val:
                    data["notice_period"]["value"] = normalized
                    break
        return data

    # ── MAIN PIPELINE ──────────────────────────────────────────────────────────

    def process_contract(self, pdf_path: str, filename: str) -> dict:
        # 1. Hash
        file_hash = self.compute_hash(pdf_path)

        # 2. Extract text
        pages     = self.extract_text_with_pages(pdf_path)
        full_text = "\n".join(p["text"] for p in pages)

        # 3. Semantic chunking
        chunks = self.semantic_chunk(pages)

        # 4. Batch LLM extraction (max 24 chunks → ~4 API calls)
        batch_size  = 6
        all_results = []
        api_calls   = 0

        for i in range(0, min(len(chunks), 24), batch_size):
            batch  = chunks[i:i + batch_size]
            result = self.extract_batch(batch)
            api_calls += 1
            if result:
                all_results.append(result)
            if api_calls % 2 == 0:
                time.sleep(1)   # rate control every 2 calls
            else:
                time.sleep(0.3)

        # 5. Merge results
        merged = self.merge_results(all_results)

        # 6. Requery missing fields
        merged     = self.requery_missing(merged, full_text)
        api_calls += 1

        # 7. Normalize
        merged = self.normalize(merged)

        # 8. Embeddings for RAG (max 30 chunks)
        chunk_texts = [c["text"] for c in chunks[:30]]
        embeddings  = self.embed_texts(chunk_texts)
        api_calls  += len(chunk_texts)

        # 9. Risk scoring (no API call)
        risk = self.calculate_risk(merged)

        return {
            "filename":   filename,
            "file_hash":  file_hash,
            "total_pages": len(pages),
            "full_text":  full_text,
            "fields":     merged,
            "risk":       risk,
            "chunks":     chunks[:30],
            "embeddings": embeddings.tolist(),
            "processing_stats": {
                "total_chunks":     len(chunks),
                "processed_chunks": min(len(chunks), 24),
                "api_calls":        api_calls,
            },
        }
