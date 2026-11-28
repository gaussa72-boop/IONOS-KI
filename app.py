import os
import re
import time
import urllib.request
import urllib.error
import json
from flask import Flask, jsonify, render_template, request, session, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash
from flask_login import LoginManager, UserMixin, current_user, login_user, logout_user

app = Flask(__name__)

from agent_bridge import register_agent_bridge
register_agent_bridge(
    app,
    agent_id="ionos-ki",
    display_name="IONOS-KI",
    persona="Du bist ein technischer Forschungs- und Entwicklungsagent. Du analysierst Softwarearchitektur, Datenflüsse, KI-Systeme und Tests.",
)

AI_PROVIDER = os.getenv("AI_PROVIDER", "openai").strip().lower()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini").strip()

# SECURITY HARDENING
from collections import defaultdict, deque
from time import monotonic
_SEC_RATE=defaultdict(deque)
@app.before_request
def _sec_before():
    max_body=18*1024*1024 if request.path=="/api/vision" else 1048576
    if request.content_length and request.content_length > max_body: return jsonify(error="Request too large."),413
    if request.path in {"/.env","/.git/config","/server.py","/app.py","/main.py","/package.json","/requirements.txt","/render.yaml","/Procfile"} or request.path.startswith("/.git/") or request.path.startswith("/.env"): return jsonify(error="Not Found."),404
    q=_SEC_RATE[request.remote_addr or "unknown"]; now=monotonic()
    while q and now-q[0]>60:q.popleft()
    if len(q)>=(30 if request.method in {"POST","PUT","PATCH","DELETE"} else 120): return jsonify(error="Too many requests. Please try again later."),429
    q.append(now)
@app.after_request
def _sec_headers(response):
    response.headers.setdefault("X-Content-Type-Options","nosniff")
    response.headers.setdefault("X-Frame-Options","DENY")
    response.headers.setdefault("Referrer-Policy","strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy","camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy","same-origin")
    response.headers.setdefault("Strict-Transport-Security","max-age=31536000; includeSubDomains")
    if request.path.startswith("/api/"): response.headers["Cache-Control"]="no-store"
    origin=request.headers.get("Origin","")
    allowed_origins={"https://zenmachanik-rea.onrender.com"}
    if origin in allowed_origins:
        response.headers["Access-Control-Allow-Origin"]=origin
        response.headers["Vary"]="Origin"
        response.headers["Access-Control-Allow-Methods"]="POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"]="Content-Type"
        response.headers["Access-Control-Max-Age"]="600"
    response.headers.pop("Server",None)
    return response



app.config["SECRET_KEY"] = os.getenv("SECRET_KEY") or (_ for _ in ()).throw(RuntimeError("SECRET_KEY must be configured"))
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", "sqlite:///users.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SESSION_COOKIE_SECURE"] = True
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

@app.get("/health")
@app.get("/api/health")
def health():
    configured=bool(os.getenv("OPENAI_API_KEY","").strip() or os.getenv("OPENROUTER_API_KEY","").strip())
    return jsonify({"status":"ok","project":"IONOS-KI","version":"IONOS 7","model":OPENROUTER_MODEL if AI_PROVIDER=="openrouter" else OPENAI_MODEL,"provider":AI_PROVIDER,"ai_configured":configured,"ai_enabled":os.getenv("AI_ENABLED","true").lower()=="true","game_engine":"active","time":int(time.time())})

@app.get("/engine")
def engine():
    return send_from_directory(".", "game_engine.html")

@app.get("/game_engine.js")
def engine_js():
    return send_from_directory(".", "game_engine.js")

@app.get("/")
def index():
    return render_template("index.html", user=(current_user.username if current_user.is_authenticated else "Adriano Gauß"))

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method=="POST":
        username=(request.form.get("username") or "").strip()
        password=request.form.get("password") or ""
        if not username or not password: return "Benutzername und Passwort erforderlich.",400
        if User.query.filter_by(username=username).first(): return "Benutzername existiert bereits.",409
        db.session.add(User(username=username,password=generate_password_hash(password)))
        db.session.commit()
        return '<script>location.href="/login"</script>'
    return render_template("register.html")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        username=(request.form.get("username") or "").strip()
        password=request.form.get("password") or ""
        user=User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password,password):
            login_user(user)
            return '<script>location.href="/"</script>'
        return "Ungültige Anmeldedaten.",401
    return render_template("login.html")

@app.get("/logout")
def logout():
    logout_user()
    return '<script>location.href="/"</script>'

def _local_reply(message):
    m=message.lower()
    if any(k in m for k in ("code","python","javascript","html","css","github","render")):
        return "Ich habe den technischen Kontext erkannt. Ich kann Architektur, Code, Tests und Deployment-Schritte strukturieren und die Antwort in konkrete nächste Aktionen zerlegen."
    if any(k in m for k in ("idee","projekt","bauen","app","webseite","notiz")):
        return "Idee erkannt. Ich zerlege sie in Ziel, Anforderungen, Architektur, Umsetzung, Tests und nächste Schritte."
    if any(k in m for k in ("bild","design","logo","ui")):
        return "Design-Modus aktiv. Ich kann Layout, Komponenten, Typografie, Abstände und responsive Verhalten als umsetzbare Spezifikation ausarbeiten."
    if any(k in m for k in ("lernen","erkläre","warum","wie")):
        return "Erklärmodus aktiv. Ich strukturiere das Thema verständlich, nenne Annahmen und trenne Fakten, Beispiele und offene Punkte."
    return "IONOS-KI hat deine Anfrage analysiert. Ich kann Wissen strukturieren, Ideen in Projekte übersetzen, Code erzeugen und komplexe Aufgaben in überprüfbare Schritte zerlegen."



def load_author_research_context():
    """Load the author's curated research concepts without changing this agent's identity."""
    from pathlib import Path
    try:
        return Path(__file__).with_name("research").joinpath("ADRIANO_IDEENWISSEN.md").read_text(encoding="utf-8")
    except OSError:
        app.logger.warning("Author research knowledge file is unavailable")
        return ""

def _openai_reply(message, history, model=None):
    from openai import OpenAI
    openai_key=os.getenv("OPENAI_API_KEY","").strip()
    router_key=os.getenv("OPENROUTER_API_KEY","").strip()
    use_router=(AI_PROVIDER=="openrouter" and bool(router_key)) or (not openai_key and bool(router_key))
    research_context=load_author_research_context()
    if use_router:
        client=OpenAI(api_key=router_key,base_url="https://openrouter.ai/api/v1",timeout=55.0,max_retries=0)
        response=client.chat.completions.create(
            model=OPENROUTER_MODEL,
            messages=[
                {"role":"system","content":"Du bist IONOS-KI V2. Arbeite präzise, strukturiert, kontextbewusst und ehrlich. Prüfe Annahmen und behaupte keine nicht ausgeführten Aktionen.\\n\\nAutorenspezifisches Forschungswissen; Evidenzstatus klar kennzeichnen:\\n"+research_context},
                *history[-12:],
                {"role":"user","content":message}
            ]
        )
        return response.choices[0].message.content.strip() if response.choices[0].message.content else None
    if not openai_key:
        return None
    client=OpenAI(api_key=openai_key,timeout=55.0,max_retries=0)
    options={
        "model":OPENAI_MODEL,
        "instructions":"Du bist IONOS-KI V2. Arbeite präzise, strukturiert, kontextbewusst und ehrlich. Prüfe Annahmen und behaupte keine nicht ausgeführten Aktionen.\\n\\nAutorenspezifisches Forschungswissen; Evidenzstatus klar kennzeichnen:\\n"+research_context,
        "input":[*history[-12:],{"role":"user","content":message}],
        "store":False
    }
    if os.getenv("ENABLE_WEB_SEARCH","true").lower()=="true":
        options["tools"]=[{"type":"web_search","search_context_size":"medium"}]
        options["tool_choice"]="auto"
    response=client.responses.create(**options)
    return response.output_text.strip() if response.output_text else None

@app.get("/api/models")
def models():
    configured=bool(os.getenv("OPENAI_API_KEY","").strip() or os.getenv("OPENROUTER_API_KEY","").strip())
    provider="openrouter" if ((AI_PROVIDER=="openrouter" and os.getenv("OPENROUTER_API_KEY")) or (not os.getenv("OPENAI_API_KEY") and os.getenv("OPENROUTER_API_KEY"))) else "openai"
    model=OPENROUTER_MODEL if provider=="openrouter" else OPENAI_MODEL
    return jsonify({"default":model,"provider":provider,"configured":configured,"models":[{"id":model,"provider":provider,"name":model}] if configured else []})

@app.post("/api/chat")
def api_chat():
    data=request.get_json(silent=True) or {}
    message=str(data.get("message") or "").strip()
    if not message:return jsonify({"ok":False,"error":"Bitte gib eine Nachricht ein."}),400
    if len(message)>12000:return jsonify({"ok":False,"error":"Nachricht ist zu lang (max. 12.000 Zeichen)."}),413
    if os.getenv("AI_ENABLED","true").strip().lower()!="true":return jsonify({"ok":False,"error":"KI ist mit AI_ENABLED=false deaktiviert."}),503
    if not (os.getenv("OPENAI_API_KEY","").strip() or os.getenv("OPENROUTER_API_KEY","").strip()):
        return jsonify({"ok":True,"reply":_local_reply(message),"provider":"offline","model":"IONOS Offline-Reflexion","ai_mode":"offline","notice":"Kein externer API-Key konfiguriert; dies ist eine lokale Regelantwort und kein generatives Sprachmodell."}),200
    history=data.get("history") if isinstance(data.get("history"),list) else []
    clean=[]
    for item in history[-12:]:
        if isinstance(item,dict) and item.get("role") in {"user","assistant"} and isinstance(item.get("content"),str):
            clean.append({"role":item["role"],"content":item["content"].strip()[:12000]})
    try:
        reply=_openai_reply(message,clean,data.get("model"))
        if not reply:return jsonify({"ok":False,"error":"Das KI-Modell hat keine Antwort geliefert."}),502
        provider="openrouter" if ((AI_PROVIDER=="openrouter" and os.getenv("OPENROUTER_API_KEY")) or (not os.getenv("OPENAI_API_KEY") and os.getenv("OPENROUTER_API_KEY"))) else "openai"
        model=OPENROUTER_MODEL if provider=="openrouter" else OPENAI_MODEL
        return jsonify({"ok":True,"reply":reply,"model":model,"provider":provider}),200
    except Exception:
        app.logger.exception("IONOS-KI provider request failed")
        return jsonify({"ok":False,"error":"KI-Anfrage fehlgeschlagen. Prüfe API-Key, Modellfreigabe und Guthaben."}),502

@app.post("/api/vision")
def api_vision():
    data=request.get_json(silent=True) or {}
    prompt=str(data.get("prompt") or "").strip()
    images=data.get("images") if isinstance(data.get("images"),list) else [data.get("image")]
    images=[str(x or "") for x in images if x]
    if not prompt:return jsonify(ok=False,error="Bitte einen Analyseauftrag senden."),400
    if len(prompt)>12000:return jsonify(ok=False,error="Analyseauftrag ist zu lang."),413
    if not 1<=len(images)<=6:return jsonify(ok=False,error="Bitte ein bis sechs Referenzbilder senden."),400
    if any(not re.fullmatch(r"data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+",image) for image in images):
        return jsonify(ok=False,error="Ungültiges Bildformat. Erlaubt sind JPEG, PNG und WebP."),400
    if sum(len(image) for image in images)>17_500_000:return jsonify(ok=False,error="Die Referenzbilder sind zusammen zu groß."),413
    openai_key=os.getenv("OPENAI_API_KEY","").strip()
    router_key=os.getenv("OPENROUTER_API_KEY","").strip()
    use_router=(AI_PROVIDER=="openrouter" and bool(router_key)) or (not openai_key and bool(router_key))
    if use_router:
        from openai import OpenAI
        client=OpenAI(api_key=router_key,base_url="https://openrouter.ai/api/v1")
        model=OPENROUTER_MODEL
    elif openai_key:
        from openai import OpenAI
        client=OpenAI(api_key=openai_key)
        model=OPENAI_MODEL
    else:
        return jsonify(ok=False,error="Für Bildanalyse muss ein OpenAI- oder OpenRouter-API-Key in IONOS-KI Render Environment hinterlegt sein."),503
    try:
        response=client.chat.completions.create(
            model=model,
            messages=[
                {"role":"system","content":"Du bist IONOS-KI Vision. Analysiere ausschließlich sichtbare, nicht-sensitive Bildelemente. Identifiziere keine realen Personen und leite keine sensiblen Eigenschaften ab. Antworte auf Deutsch und trenne Beobachtung von kreativer Interpretation."},
                {"role":"user","content":[{"type":"text","text":prompt},*[{"type":"image_url","image_url":{"url":image,"detail":"low"}} for image in images]]}
            ],
            max_tokens=1400
        )
        answer=response.choices[0].message.content
        if not answer:return jsonify(ok=False,error="Das Bildmodell hat keine Antwort geliefert."),502
        return jsonify(ok=True,reply=answer,provider="openrouter" if use_router else "openai",model=model),200
    except Exception:
        app.logger.exception("IONOS vision provider request failed")
        return jsonify(ok=False,error="Bildanalyse fehlgeschlagen. Prüfe Vision-Modell, API-Key und Guthaben."),502


@app.post("/api/reset")
def reset_chat():
    return jsonify({"ok":True})


# ULTIMA Agent Nexus: registry-backed, read-only project and agent directory.
@app.get("/agents")
def ultima_agents_page():
    return render_template("agents.html")

@app.get("/api/agents")
def ultima_agents_api():
    from pathlib import Path
    registry_path = Path(__file__).with_name("agents.json")
    try:
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        app.logger.exception("ULTIMA agent registry unavailable")
        return jsonify({"ok": False, "error": "Agent registry unavailable"}), 503
    return jsonify(registry), 200
