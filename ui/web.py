# ui/web.py
import json
import random
import uuid
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Flask, render_template, request, redirect, url_for, session

QUESTIONS_FILE = Path("data/questions_medications.json")

# Persist quiz results across runs
RESULTS_FILE = Path("data/results/sessions.jsonl")
RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.secret_key = "dev-change-me"  # OK for local dev; change later


# ---------- Results persistence ----------

def append_result(record: dict) -> None:
    """
    Append a single quiz run record to a JSON Lines file.
    One JSON object per line = easy to append and parse later.
    """
    RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_recent_results(limit: int = 10) -> list[dict]:
    """
    Load the most recent quiz run records from the JSONL file.
    Returns newest-first.
    """
    if not RESULTS_FILE.exists():
        return []

    with RESULTS_FILE.open("r", encoding="utf-8") as f:
        lines = [ln.strip() for ln in f.readlines() if ln.strip()]

    records = []
    for ln in lines:
        try:
            records.append(json.loads(ln))
        except json.JSONDecodeError:
            # Skip malformed lines rather than crashing
            continue

    return records[-limit:][::-1]  # newest first


# ---------- Question loading + caching ----------

_question_lookup_cache = None


def load_questions():
    data = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))
    return data["questions"]


def get_question_lookup():
    """
    Cache questions in memory so we can fetch by ID quickly without storing
    full question objects in the (cookie-based) session.
    """
    global _question_lookup_cache
    if _question_lookup_cache is None:
        questions = load_questions()
        _question_lookup_cache = {q["id"]: q for q in questions}
    return _question_lookup_cache


# ---------- UI defaults + template injection ----------

def ui_defaults():
    return {
        "fancy": True,
        "show_progress": True,
        "encouragement": True,
        "animations": True,
    }


@app.context_processor
def inject_ui_settings():
    """Make `ui` available in every template."""
    ui = session.get("ui", ui_defaults())
    d = ui_defaults()
    if ui:
        d.update(ui)
    return {"ui": d}


# ---------- Routes ----------

@app.get("/")
def index():
    return render_template("index.html")


@app.post("/start")
def start():
    # Core quiz settings
    count = int(request.form.get("count", 20))
    randomize = request.form.get("randomize") == "on"
    feedback_enabled = request.form.get("feedback") == "on"

    # Track settings for later reporting
    session["randomize"] = randomize
    session["feedback_enabled"] = feedback_enabled

    # Reset result write guard for this run
    session["result_saved"] = False

    # UI settings (user configurable)
    session["ui"] = {
        "fancy": request.form.get("fancy") == "on",
        "show_progress": request.form.get("show_progress") == "on",
        "encouragement": request.form.get("encouragement") == "on",
        "animations": request.form.get("animations") == "on",
    }

    # Build question list (DO NOT store full questions in session)
    questions = list(get_question_lookup().values())

    if randomize:
        random.shuffle(questions)

    # Cap count safely to available questions
    count = max(1, min(count, len(questions)))

    picked = questions[:count]
    session["question_ids"] = [q["id"] for q in picked]  # ✅ small session payload

    # Session state
    session["quiz_id"] = str(uuid.uuid4())
    session["count"] = count
    session["idx"] = 0
    session["correct"] = 0

    session.pop("last_feedback", None)

    return redirect(url_for("quiz"))


@app.get("/quiz")
def quiz():
    idx = session.get("idx", 0)
    ids = session.get("question_ids", [])
    count = session.get("count", 0)

    if not ids or count <= 0:
        return redirect(url_for("index"))

    if idx >= count:
        return redirect(url_for("result"))

    qid = ids[idx]
    q = get_question_lookup().get(qid)
    if not q:
        return redirect(url_for("index"))

    return render_template("quiz.html", q=q, idx=idx, count=count)


@app.post("/answer")
def answer():
    idx = session.get("idx", 0)
    ids = session.get("question_ids", [])
    count = session.get("count", 0)

    if not ids or count <= 0 or idx >= count:
        return redirect(url_for("result"))

    qid = ids[idx]
    q = get_question_lookup().get(qid)
    if not q:
        return redirect(url_for("index"))

    mode = q.get("selection_mode", "single")

    # Read answer(s)
    if mode == "multiple":
        chosen = request.form.getlist("choice")
    else:
        one = request.form.get("choice")
        chosen = [one] if one else []

    # Normalize & grade (strict matching)
    correct_norm = sorted([c.lower().strip() for c in q["correct_options"]])
    chosen_norm = sorted([c.lower().strip() for c in chosen])

    is_correct = chosen_norm == correct_norm
    if is_correct:
        session["correct"] = session.get("correct", 0) + 1

    # Store feedback details (small)
    session["last_feedback"] = {
        "prompt": q["prompt"],
        "selection_mode": mode,
        "chosen": chosen,
        "correct_options": q["correct_options"],
        "is_correct": is_correct,
        "idx": idx,
        "count": count,
    }

    # Study mode: show feedback
    if session.get("feedback_enabled", True):
        return redirect(url_for("feedback"))

    # Exam mode: skip feedback and advance
    session["idx"] = idx + 1
    session.pop("last_feedback", None)

    if session["idx"] >= count:
        return redirect(url_for("result"))
    return redirect(url_for("quiz"))


@app.get("/feedback")
def feedback():
    fb = session.get("last_feedback")
    if not fb:
        return redirect(url_for("quiz"))
    return render_template("feedback.html", fb=fb)


@app.post("/next")
def next_question():
    idx = session.get("idx", 0)
    count = session.get("count", 0)

    session["idx"] = idx + 1
    session.pop("last_feedback", None)

    if session["idx"] >= count:
        return redirect(url_for("result"))
    return redirect(url_for("quiz"))


@app.get("/result")
def result():
    count = session.get("count", 0)
    correct = session.get("correct", 0)
    percent = round((correct / count) * 100, 1) if count else 0.0

    # Save only once per quiz
    if session.get("result_saved") is not True:
        tz = ZoneInfo("America/Phoenix")  # AZ time (no DST)
        record = {
            "timestamp": datetime.now(tz).isoformat(),
            "quiz_id": session.get("quiz_id"),
            "count": count,
            "correct": correct,
            "percent": percent,
            "randomize": session.get("randomize", None),
            "feedback_enabled": session.get("feedback_enabled", None),
            "ui": session.get("ui", {}),
        }
        append_result(record)
        session["result_saved"] = True

    return render_template("result.html", correct=correct, count=count, percent=percent)


@app.get("/history")
def history():
    records = load_recent_results(limit=10)
    return render_template("history.html", records=records)


@app.get("/debug/multi")
def debug_multi():
    """
    Jumps you to the first multi-answer question in the current quiz selection,
    if one exists. Useful for testing checkbox behavior.
    """
    ids = session.get("question_ids", [])
    if not ids:
        return redirect(url_for("index"))

    lookup = get_question_lookup()

    for i, qid in enumerate(ids):
        q = lookup.get(qid)
        if not q:
            continue
        if q.get("selection_mode") == "multiple" or len(q.get("correct_options", [])) > 1:
            session["idx"] = i
            return redirect(url_for("quiz"))

    return "No multi-answer questions found in this quiz selection.", 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5005, debug=True)