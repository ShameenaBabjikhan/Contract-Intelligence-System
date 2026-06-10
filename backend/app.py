from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
import os
import time
from dotenv import load_dotenv
from extractor import ContractExtractor
from database import ContractDatabase
from query_engine import ContractQueryEngine

load_dotenv()

app = Flask(__name__, template_folder="../frontend/templates", static_folder="../frontend/static")
CORS(app)

UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
MONGO_URI      = os.environ.get("MONGO_URI", "mongodb://localhost:27017/")

extractor    = ContractExtractor(GEMINI_API_KEY)
db           = ContractDatabase(MONGO_URI)
query_engine = ContractQueryEngine(GEMINI_API_KEY, db)


# ── ROUTES ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/upload", methods=["POST"])
def upload_contract():
    if "file" not in request.files:
        return jsonify({"error": "No file provided"}), 400

    file = request.files["file"]
    if not file.filename.lower().endswith(".pdf"):
        return jsonify({"error": "Only PDF files are supported"}), 400

    filepath = os.path.join(UPLOAD_FOLDER, file.filename)
    file.save(filepath)

    try:
        # ── Duplicate detection ──
        file_hash = extractor.compute_hash(filepath)
        existing  = db.find_by_hash(file_hash)
        if existing:
            existing["duplicate"] = True
            existing["message"]   = "Contract already exists in portfolio."
            return jsonify({"success": True, "data": existing})

        # ── Process ──
        start  = time.time()
        result = extractor.process_contract(filepath, file.filename)
        elapsed = round((time.time() - start) * 1000)
        result["processing_stats"]["total_time_ms"] = elapsed

        # ── Save ──
        doc_id          = db.save_contract(result)
        result["_id"]   = str(doc_id)
        result["duplicate"] = False
        return jsonify({"success": True, "data": result})

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/contracts", methods=["GET"])
def list_contracts():
    return jsonify(db.list_contracts())


@app.route("/api/contracts/<contract_id>", methods=["GET"])
def get_contract(contract_id):
    contract = db.get_contract(contract_id)
    if not contract:
        return jsonify({"error": "Not found"}), 404
    return jsonify(contract)


@app.route("/api/contracts/<contract_id>", methods=["DELETE"])
def delete_contract(contract_id):
    db.delete_contract(contract_id)
    return jsonify({"success": True})


@app.route("/api/query", methods=["POST"])
def query_contracts():
    data     = request.json or {}
    question = data.get("question", "").strip()
    ids      = data.get("contract_ids", [])

    if not question:
        return jsonify({"error": "No question provided"}), 400

    try:
        answer = query_engine.answer(question, ids)
        return jsonify(answer)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/stats", methods=["GET"])
def stats():
    return jsonify(db.get_stats())


if __name__ == "__main__":
    app.run(debug=True, port=5000)
