# ui/terminal.py
import json
import random
import time
from pathlib import Path
from datetime import datetime

from config import QUESTIONS_FILE, RESULTS_FILE, DEFAULT_QUESTION_COUNT, RANDOMIZE_DEFAULT

def load_questions():
    data = json.loads(Path(QUESTIONS_FILE).read_text(encoding="utf-8"))
    return data["questions"]

def ensure_results_file():
    p = Path(RESULTS_FILE)
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text(json.dumps({"sessions": []}, indent=2), encoding="utf-8")

def save_session(session_record):
    ensure_results_file()
    p = Path(RESULTS_FILE)
    data = json.loads(p.read_text(encoding="utf-8"))
    data["sessions"].append(session_record)
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")

def prompt_int(msg, default):
    raw = input(f"{msg} [{default}]: ").strip()
    return default if raw == "" else int(raw)

def prompt_yesno(msg, default=True):
    d = "Y/n" if default else "y/N"
    raw = input(f"{msg} ({d}): ").strip().lower()
    if raw == "":
        return default
    return raw in ("y", "yes")

def ask_single(options):
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    mapping = {letters[i]: options[i] for i in range(len(options))}
    for i, opt in enumerate(options):
        print(f"  {letters[i]}) {opt}")
    while True:
        ans = input("Select one (e.g., A): ").strip().upper()
        if ans in mapping:
            return [mapping[ans]]
        print("Invalid choice. Try again.")

def ask_multiple(options):
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    mapping = {letters[i]: options[i] for i in range(len(options))}
    for i, opt in enumerate(options):
        print(f"  {letters[i]}) {opt}")
    while True:
        ans = input("Select ALL that apply (e.g., A,C): ").strip().upper().replace(" ", "")
        picks = [a for a in ans.split(",") if a]
        if picks and all(p in mapping for p in picks):
            # de-dupe while preserving order
            seen = set()
            out = []
            for p in picks:
                val = mapping[p]
                if val.lower() not in seen:
                    seen.add(val.lower())
                    out.append(val)
            return out
        print("Invalid selection. Try again.")

def normalize_list(lst):
    return sorted([x.strip().lower() for x in lst])

def run():
    questions = load_questions()

    count = prompt_int("How many questions this session?", DEFAULT_QUESTION_COUNT)
    randomize = prompt_yesno("Randomize question order?", RANDOMIZE_DEFAULT)

    if randomize:
        random.shuffle(questions)

    session = questions[:count]
    correct = 0
    responses = []

    started = time.time()

    for idx, q in enumerate(session, 1):
        print("\n" + "=" * 60)
        print(f"Q{idx}/{count}: {q['prompt']}")
        mode = q.get("selection_mode", "single")
        options = q["options"]

        if mode == "multiple":
            chosen = ask_multiple(options)
        else:
            chosen = ask_single(options)

        is_correct = normalize_list(chosen) == normalize_list(q["correct_options"])
        if is_correct:
            correct += 1
            print("✅ Correct")
        else:
            print("❌ Incorrect")
            print(f"   Correct: {', '.join(q['correct_options'])}")

        responses.append({
            "question_id": q["id"],
            "selection_mode": mode,
            "chosen": chosen,
            "correct_options": q["correct_options"],
            "is_correct": is_correct
        })

    elapsed = int(time.time() - started)
    score_pct = round((correct / count) * 100, 1)

    print("\n" + "=" * 60)
    print(f"Done! Score: {correct}/{count} ({score_pct}%)  Time: {elapsed}s")

    # save session
    session_record = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "module": "medications",
        "count": count,
        "correct": correct,
        "percent": score_pct,
        "seconds": elapsed,
        "responses": responses
    }
    save_session(session_record)
    print(f"Saved results to {RESULTS_FILE}")

if __name__ == "__main__":
    run()