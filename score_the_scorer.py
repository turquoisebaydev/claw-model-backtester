#!/usr/bin/env python3
"""
Score the Scorer — compare two evaluator models head-to-head.

Picks N random sessions, scores each with both a reference ("best") evaluator
and a candidate ("evaluated") evaluator, then reports how often they agree.

Usage:
  ./score_the_scorer.py /path/to/sessions/ \
    --best-api-base https://openrouter.ai/api/v1 \
    --best-model anthropic/claude-sonnet-4-20250514 \
    --best-api-key sk-or-... \
    --eval-api-base http://localhost:11434/v1 \
    --eval-model llama3 \
    -n 20
"""
import os, json, sys, glob, argparse, random, time
from pathlib import Path

try:
    import requests
except ImportError:
    print("Missing dependency: pip install requests")
    sys.exit(1)

# Reuse shared logic from score_sessions
from score_sessions import extract_session, call_evaluator, SCORING_PROMPT

RESULTS_FILE = os.path.join(os.path.dirname(__file__), "scorer_comparison.jsonl")


def pick_sessions(session_dirs, n, seed=None):
    """Collect all extractable sessions from dirs and return N random ones."""
    files = []
    for d in session_dirs:
        if os.path.exists(d):
            files.extend(glob.glob(os.path.join(d, "*.jsonl")))

    sessions = []
    for f in files:
        s = extract_session(f)
        if s:
            sessions.append(s)

    if not sessions:
        return []

    rng = random.Random(seed)
    n = min(n, len(sessions))
    return rng.sample(sessions, n)


def main():
    parser = argparse.ArgumentParser(
        description="Score the Scorer — compare two evaluator models head-to-head"
    )
    parser.add_argument("session_dirs", nargs="+",
                        help="Directories containing .jsonl session files")
    parser.add_argument("-n", type=int, default=10,
                        help="Number of random sessions to evaluate (default: 10)")
    parser.add_argument("--seed", type=int, default=None,
                        help="Random seed for reproducible session selection")

    # Best (reference) evaluator
    parser.add_argument("--best-api-base",
                        default=os.environ.get("BEST_API_BASE", "https://openrouter.ai/api/v1"),
                        help="API base for reference evaluator")
    parser.add_argument("--best-model",
                        default=os.environ.get("BEST_MODEL", "anthropic/claude-sonnet-4-20250514"),
                        help="Reference evaluator model name")
    parser.add_argument("--best-api-key",
                        default=os.environ.get("BEST_API_KEY", ""),
                        help="API key for reference evaluator")

    # Evaluated (candidate) evaluator
    parser.add_argument("--eval-api-base",
                        default=os.environ.get("EVAL_API_BASE", "http://localhost:11434/v1"),
                        help="API base for candidate evaluator")
    parser.add_argument("--eval-model",
                        default=os.environ.get("EVAL_MODEL", "llama3"),
                        help="Candidate evaluator model name")
    parser.add_argument("--eval-api-key",
                        default=os.environ.get("EVAL_API_KEY", ""),
                        help="API key for candidate evaluator")

    parser.add_argument("--dry-run", action="store_true",
                        help="Show selected sessions without calling LLMs")

    args = parser.parse_args()

    sessions = pick_sessions(args.session_dirs, args.n, args.seed)
    if not sessions:
        print("No extractable sessions found.")
        sys.exit(1)

    print(f"Selected {len(sessions)} sessions for comparison.")
    print(f"  Reference : {args.best_model} @ {args.best_api_base}")
    print(f"  Candidate : {args.eval_model} @ {args.eval_api_base}")
    print()

    if args.dry_run:
        for s in sessions:
            print(f"  [dry-run] {s['session_id']} (model: {s['model']})")
        sys.exit(0)

    results = []
    matches = 0
    errors = 0

    for i, session in enumerate(sessions, 1):
        sid = session["session_id"]
        print(f"[{i}/{len(sessions)}] {sid} ... ", end="", flush=True)

        try:
            best_score, best_rationale = call_evaluator(
                session, args.best_api_base, args.best_model, args.best_api_key
            )
        except Exception as e:
            print(f"BEST_ERR: {e}", file=sys.stderr)
            errors += 1
            continue

        try:
            eval_score, eval_rationale = call_evaluator(
                session, args.eval_api_base, args.eval_model, args.eval_api_key
            )
        except Exception as e:
            print(f"EVAL_ERR: {e}", file=sys.stderr)
            errors += 1
            continue

        match = best_score == eval_score
        if match:
            matches += 1

        result = {
            "session_id": sid,
            "session_model": session["model"],
            "best_evaluator": args.best_model,
            "best_score": best_score,
            "best_rationale": best_rationale,
            "eval_evaluator": args.eval_model,
            "eval_score": eval_score,
            "eval_rationale": eval_rationale,
            "match": match,
        }
        results.append(result)

        with open(RESULTS_FILE, "a") as f:
            f.write(json.dumps(result) + "\n")

        status = "MATCH" if match else f"DIFF (best={best_score}, eval={eval_score})"
        print(status)

    # Summary
    scored = len(results)
    if scored == 0:
        print("\nNo sessions scored successfully.")
        sys.exit(1)

    accuracy = (matches / scored) * 100
    print(f"\n{'='*60}")
    print(f"Score the Scorer — Results")
    print(f"{'='*60}")
    print(f"  Reference model : {args.best_model}")
    print(f"  Candidate model : {args.eval_model}")
    print(f"  Sessions scored : {scored}")
    print(f"  Errors/skipped  : {errors}")
    print(f"  Exact matches   : {matches}/{scored}")
    print(f"  Accuracy        : {accuracy:.2f}%")
    print(f"{'='*60}")

    # Score distribution breakdown
    from collections import Counter
    best_dist = Counter(r["best_score"] for r in results)
    eval_dist = Counter(r["eval_score"] for r in results)
    print(f"\n  Score distribution (1/2/3):")
    print(f"    Reference : {best_dist.get(1,0)} / {best_dist.get(2,0)} / {best_dist.get(3,0)}")
    print(f"    Candidate : {eval_dist.get(1,0)} / {eval_dist.get(2,0)} / {eval_dist.get(3,0)}")

    # Off-by breakdown for mismatches
    mismatches = [r for r in results if not r["match"]]
    if mismatches:
        off_by_1 = sum(1 for r in mismatches if abs(r["best_score"] - r["eval_score"]) == 1)
        off_by_2 = sum(1 for r in mismatches if abs(r["best_score"] - r["eval_score"]) == 2)
        print(f"\n  Mismatches: {len(mismatches)} total — {off_by_1} off-by-1, {off_by_2} off-by-2")

    print(f"\nDetailed results saved to: {RESULTS_FILE}")


if __name__ == "__main__":
    main()
