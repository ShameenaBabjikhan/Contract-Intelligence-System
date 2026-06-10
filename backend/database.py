from pymongo import MongoClient, ASCENDING
from bson import ObjectId
from datetime import datetime


class ContractDatabase:
    DB_NAME         = "lexai_db"
    COLLECTION_NAME = "lexai_contracts"

    def __init__(self, mongo_uri: str):
        self.client     = MongoClient(mongo_uri)
        self.db         = self.client[self.DB_NAME]
        self.collection = self.db[self.COLLECTION_NAME]

        # Indexes
        self.collection.create_index("filename")
        self.collection.create_index("file_hash", unique=True, sparse=True)
        self.collection.create_index("fields.contract_type.value")
        self.collection.create_index("risk.risk_level")
        self.collection.create_index([("created_at", ASCENDING)])

    # ── FIND BY HASH ──────────────────────────────────────────────────────────

    def find_by_hash(self, file_hash: str) -> dict | None:
        doc = self.collection.find_one({"file_hash": file_hash})
        if doc:
            doc["_id"] = str(doc["_id"])
        return doc

    # ── SAVE ──────────────────────────────────────────────────────────────────

    def save_contract(self, data: dict) -> ObjectId:
        data["created_at"] = datetime.utcnow().isoformat()
        try:
            result = self.collection.insert_one(data)
            return result.inserted_id
        except Exception:
            existing = self.collection.find_one({"file_hash": data.get("file_hash")})
            return existing["_id"] if existing else None

    # ── LIST (lightweight — no embeddings/chunks/full_text) ───────────────────

    def list_contracts(self) -> list[dict]:
        docs = self.collection.find(
            {},
            {"full_text": 0, "embeddings": 0, "chunks": 0}
        )
        out = []
        for doc in docs:
            doc["_id"] = str(doc["_id"])
            out.append(doc)
        return out

    # ── GET ONE ───────────────────────────────────────────────────────────────

    def get_contract(self, contract_id: str) -> dict | None:
        try:
            doc = self.collection.find_one({"_id": ObjectId(contract_id)})
            if doc:
                doc["_id"] = str(doc["_id"])
            return doc
        except Exception:
            return None

    # ── GET MANY BY IDS ───────────────────────────────────────────────────────

    def get_contracts_by_ids(self, ids: list[str]) -> list[dict]:
        if not ids:
            return self.get_all_contracts()
        oids = [ObjectId(i) for i in ids if i]
        docs = list(self.collection.find({"_id": {"$in": oids}}))
        for doc in docs:
            doc["_id"] = str(doc["_id"])
        return docs

    def get_all_contracts(self) -> list[dict]:
        docs = list(self.collection.find({}))
        for doc in docs:
            doc["_id"] = str(doc["_id"])
        return docs

    # ── DELETE ────────────────────────────────────────────────────────────────

    def delete_contract(self, contract_id: str):
        try:
            self.collection.delete_one({"_id": ObjectId(contract_id)})
        except Exception:
            pass

    # ── STATS ─────────────────────────────────────────────────────────────────

    def get_stats(self) -> dict:
        total = self.collection.count_documents({})

        by_type = list(self.collection.aggregate([
            {"$group": {"_id": "$fields.contract_type.value", "count": {"$sum": 1}}},
            {"$sort":  {"count": -1}},
        ]))

        by_risk = list(self.collection.aggregate([
            {"$group": {"_id": "$risk.risk_level", "count": {"$sum": 1}}},
        ]))

        # Average risk percent
        avg_risk_pipeline = [
            {"$group": {"_id": None, "avg": {"$avg": "$risk.risk_percent"}}},
        ]
        avg_result = list(self.collection.aggregate(avg_risk_pipeline))
        avg_risk   = round(avg_result[0]["avg"], 1) if avg_result else 0

        # Most common missing fields
        missing_pipeline = [
            {"$project": {"issues": "$risk.issues"}},
            {"$unwind": "$issues"},
            {"$group":  {"_id": "$issues", "count": {"$sum": 1}}},
            {"$sort":   {"count": -1}},
            {"$limit":  5},
        ]
        missing_fields = list(self.collection.aggregate(missing_pipeline))

        return {
            "total_contracts":  total,
            "avg_risk_percent": avg_risk,
            "by_type":  [{"type":  r["_id"] or "Unknown", "count": r["count"]} for r in by_type],
            "by_risk":  [{"level": r["_id"] or "Unknown", "count": r["count"]} for r in by_risk],
            "top_missing_fields": [{"field": r["_id"], "count": r["count"]} for r in missing_fields],
        }
