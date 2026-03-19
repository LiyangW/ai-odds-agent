from __future__ import annotations

from flask import Flask, Response, jsonify, render_template, request, stream_with_context

from .agent import OddsAgentService
from .config import model_options_payload, settings


app = Flask(__name__)
app.config["SECRET_KEY"] = settings.secret_key
service = OddsAgentService()


@app.get("/")
def index():
    return render_template(
        "index.html",
        llm_configured=bool(settings.openai_api_key),
        selected_model=settings.openai_model,
        model_options=model_options_payload(),
    )


@app.get("/api/health")
def health():
    return jsonify({"status": "ok"})


@app.post("/api/briefing")
def briefing():
    payload = request.get_json(silent=True) or {}
    model_name = str(payload.get("model_name", "")).strip() or None
    try:
        session = service.generate_briefing(model_name=model_name)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(service.session_payload(session))


@app.post("/api/chat")
def chat():
    payload = request.get_json(silent=True) or {}
    session_id = str(payload.get("session_id", "")).strip()
    question = str(payload.get("question", "")).strip()
    if not session_id:
        return jsonify({"error": "session_id is required"}), 400
    if not question:
        return jsonify({"error": "question is required"}), 400
    try:
        return jsonify(service.answer_question(session_id, question))
    except KeyError:
        return jsonify({"error": "Unknown briefing session"}), 404


@app.post("/api/chat/stream")
def chat_stream():
    payload = request.get_json(silent=True) or {}
    session_id = str(payload.get("session_id", "")).strip()
    question = str(payload.get("question", "")).strip()
    if not session_id:
        return jsonify({"error": "session_id is required"}), 400
    if not question:
        return jsonify({"error": "question is required"}), 400
    if session_id not in service.sessions:
        return jsonify({"error": "Unknown briefing session"}), 404

    return Response(
        stream_with_context(service.stream_answer_question(session_id, question)),
        mimetype="application/x-ndjson",
    )


if __name__ == "__main__":
    app.run(debug=True)
