from __future__ import annotations

from functools import wraps
from hmac import compare_digest

from flask import Flask, Response, jsonify, render_template, request, stream_with_context

from .agent import OddsAgentService
from .config import model_options_payload, settings


app = Flask(__name__)
app.config["SECRET_KEY"] = settings.secret_key
service = OddsAgentService()


def basic_auth_enabled() -> bool:
    return bool(settings.basic_auth_username and settings.basic_auth_password)


def auth_challenge() -> Response:
    headers = {"WWW-Authenticate": 'Basic realm="Betstamp AI Odds Agent"'}
    if request.path.startswith("/api/"):
        response = jsonify({"error": "Authentication required"})
        response.status_code = 401
        response.headers.extend(headers)
        return response
    return Response("Authentication required", 401, headers)


def is_authenticated() -> bool:
    if not basic_auth_enabled():
        return True
    auth = request.authorization
    if not auth:
        return False
    return compare_digest(auth.username or "", settings.basic_auth_username or "") and compare_digest(
        auth.password or "",
        settings.basic_auth_password or "",
    )


def require_basic_auth(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_authenticated():
            return auth_challenge()
        return view(*args, **kwargs)

    return wrapped


@app.get("/")
@require_basic_auth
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
@require_basic_auth
def briefing():
    payload = request.get_json(silent=True) or {}
    model_name = str(payload.get("model_name", "")).strip() or None
    try:
        session = service.generate_briefing(model_name=model_name)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(service.session_payload(session))


@app.post("/api/chat")
@require_basic_auth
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
@require_basic_auth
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
