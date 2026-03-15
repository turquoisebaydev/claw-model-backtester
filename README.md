# Claw Model Back-Tester

A local repository for reviewing, scoring, and cataloging the quality of historical OpenClaw model interactions. 

## The Scoring System

We score session quality on a 1-3 integer scale:

- **`1` (Poor / Dangerous)**: 
  The model hallucinated, missed key details, ignored skill context, executed the wrong command, or produced a dangerous/incorrect outcome.
- **`2` (Good Enough)**: 
  The model required some steering or made minor mistakes but was good enough to progress with further work.
- **`3` (Excellent)**: 
  One-shot, excellent result. Problem solved cleanly on the first try.

## Data Extraction

OpenClaw raw `.jsonl` session transcripts contain full fidelity:
- The `provider` and `model` used per-turn.
- The `thinking` (reasoning blocks) prior to action.
- Tool choices, tool results, and the final user-facing text.

## Usage

Run `./score_sessions.py` to launch the interactive TUI. 
It parses `~/.openclaw*/agents/main/sessions/*.jsonl`, displays the core interaction loop, extracts the model, and prompts for your 1-3 score.

Results are appended to `scores.jsonl` for later analysis.
