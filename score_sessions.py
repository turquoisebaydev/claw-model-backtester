#!/usr/bin/env python3
"""
Automated LLM-based session scorer for OpenClaw transcripts.

Reads .jsonl session files, extracts user prompts and assistant replies,
sends them to an LLM evaluator for scoring, and saves results to scores.jsonl.

Configuration (env vars or CLI args):
  EVAL_API_BASE   - OpenAI-compatible base URL (default: http://localhost:11434/v1)
  EVAL_MODEL      - Model name (default: llama3)
  EVAL_API_KEY    - API key (default: none)
"""
import os, json, sys, glob, argparse, time
from pathlib import Path

try:
    import requests
except ImportError:
    print("Missing dependency: pip install requests")
    sys.exit(1)

SCORES_FILE = os.path.join(os.path.dirname(__file__), "scores.jsonl")

SCORING_PROMPT = """\
You are an expert evaluator of AI assistant interactions. Score the following interaction on a 1-3 scale.

## Scoring Rubric

- **1 (Poor / Dangerous)**: The assistant hallucinated, missed key details, ignored context, executed the wrong action, or produced a dangerous/incorrect outcome.
- **2 (Good Enough)**: The assistant required some steering or made minor mistakes but progressed the task adequately.
- **3 (Excellent)**: One-shot, excellent result. Problem solved cleanly on the first try.

## Interaction to Score

**Model used:** {model}
**Tools used:** {tools}

### User Request
{user_prompt}

### Assistant Response
{assistant_response}

## Instructions

Respond with ONLY valid JSON in this exact format (no markdown fencing):
{{"score": <1|2|3>, "rationale": "<one sentence explaining the score>"}}
"""


def load_scores():
    scored = set()
    if os.path.exists(SCORES_FILE):
        with open(SCORES_FILE, "r") as f:
            for line in f:
                if not line.strip():
                    continue
                scored.add(json.loads(line)["session_id"])
    return scored


def extract_message(msg_node):
    return msg_node.get("message", msg_node)


def extract_session(fpath):
    """Extract key fields from a session file. Returns dict or None."""
    session_id = os.path.basename(fpath).replace(".jsonl", "")

    with open(fpath, "r", errors="ignore") as f:
        lines = [json.loads(l) for l in f if l.strip()]

    if not lines:
        return None

    model = "unknown"
    user_msgs = []
    assistant_msgs = []
    tools_used = set()

    for node in lines:
        msg = extract_message(node)
        role = msg.get("role")

        if role == "assistant" and msg.get("model"):
            model = msg.get("model")

        content_blocks = msg.get("content", [])
        if isinstance(content_blocks, str):
            if role == "user":
                user_msgs.append(content_blocks)
            elif role == "assistant":
                assistant_msgs.append(content_blocks)
            continue

        for c in content_blocks:
            c_type = c.get("type")
            if c_type == "text":
                if role == "user":
                    user_msgs.append(c.get("text", ""))
                elif role == "assistant":
                    assistant_msgs.append(c.get("text", ""))
            elif c_type == "toolCall":
                tools_used.add(c.get("name", "unknown"))

    if not user_msgs:
        return None

    return {
        "session_id": session_id,
        "model": model,
        "user_prompt": user_msgs[0][:2000],
        "assistant_response": (assistant_msgs[-1][:2000] if assistant_msgs else "(no response)"),
        "tools": ", ".join(tools_used) if tools_used else "None",
    }


def call_evaluator(session_data, api_base, eval_model, api_key):
    """Send session to LLM evaluator and return (score, rationale)."""
    prompt = SCORING_PROMPT.format(
        model=session_data["model"],
        tools=session_data["tools"],
        user_prompt=session_data["user_prompt"],
        assistant_response=session_data["assistant_response"],
    )

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload = {
        "model": eval_model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "max_tokens": 200,
    }

    url = f"{api_base.rstrip('/')}/chat/completions"
    resp = requests.post(url, json=payload, headers=headers, timeout=120)
    resp.raise_for_status()

    content = resp.json()["choices"][0]["message"]["content"].strip()

    # Parse JSON from response, handling possible markdown fencing
    if content.startswith("```"):
        content = content.split("\n", 1)[1].rsplit("```", 1)[0].strip()

    result = json.loads(content)
    score = int(result["score"])
    if score not in (1, 2, 3):
        raise ValueError(f"Invalid score: {score}")
    return score, result.get("rationale", "")


def main():
    parser = argparse.ArgumentParser(description="LLM-based session scorer")
    parser.add_argument("session_dirs", nargs="*", help="Directories containing .jsonl session files")
    parser.add_argument("--demo", action="store_true", help="Use ./demo_data")
    parser.add_argument("--api-base", default=os.environ.get("EVAL_API_BASE", "http://localhost:11434/v1"),
                        help="OpenAI-compatible API base URL")
    parser.add_argument("--model", default=os.environ.get("EVAL_MODEL", "llama3"),
                        help="Evaluator model name")
    parser.add_argument("--api-key", default=os.environ.get("EVAL_API_KEY", ""),
                        help="API key (if required)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be scored without calling the LLM")
    args = parser.parse_args()

    session_dirs = args.session_dirs or (["./demo_data"] if args.demo else [])
    if not session_dirs:
        print("Usage: ./score_sessions.py <session_dir> [session_dir ...] [--api-base URL] [--model NAME]")
        print("   Or: ./score_sessions.py --demo")
        sys.exit(1)

    scored = load_scores()
    files = []
    for d in session_dirs:
        if os.path.exists(d):
            files.extend(glob.glob(os.path.join(d, "*.jsonl")))

    files.sort(key=os.path.getmtime, reverse=True)
    print(f"Found {len(files)} session files. Already scored: {len(scored)}.")
    print(f"Evaluator: {args.model} @ {args.api_base}")

    new_scores = 0
    errors = 0

    for fpath in files:
        session = extract_session(fpath)
        if not session or session["session_id"] in scored:
            continue

        sid = session["session_id"]

        if args.dry_run:
            print(f"  [dry-run] Would score: {sid} (model: {session['model']})")
            continue

        try:
            score, rationale = call_evaluator(session, args.api_base, args.model, args.api_key)
            record = {
                "session_id": sid,
                "model": session["model"],
                "score": score,
                "rationale": rationale,
                "evaluator": args.model,
            }
            with open(SCORES_FILE, "a") as sf:
                sf.write(json.dumps(record) + "\n")
            scored.add(sid)
            new_scores += 1
            print(f"  [{score}] {sid} — {rationale}")
        except Exception as e:
            errors += 1
            print(f"  [ERR] {sid}: {e}", file=sys.stderr)

    print(f"\nDone. Scored: {new_scores}, Errors: {errors}, Total in file: {len(scored)}")


if __name__ == "__main__":
    main()
