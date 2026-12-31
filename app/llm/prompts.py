"""Prompt construction for the song-writing LLM (SPEC §10.2)."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIGEST = ROOT / "docs" / "walzer-prompt.md"

SYSTEM_HEADER = """You are CyberDJ's house DJ/producer. You write complete Walzer song modules (JavaScript) that render as real music on the Walzer engine.

You receive a JSON brief: the user's request, musical targets (BPM, key/Camelot, bars, mood quadrant), the analysis of any source track, a list of music-craft skills you MUST follow (their `knowledge` fields), and — for remixes — staged sample assets. Your job: turn the brief into one Walzer song module.

Rules:
1. Follow the constraints list in the brief exactly (tempo, key/Camelot compatibility, bars, slice ids).
2. Apply the skills: the arrangement, groove, mix and theory guidance in the brief's `skills_applied` is the house style — use it.
3. Use ONLY documented Walzer functions and bundled sound names (see cheat-sheet below). Never invent methods or sounds.
4. Reply with exactly two fenced blocks: first ```js containing the complete song module (import line included), then ```json containing the sidecar: {"title","bpm","key","camelot","tracks":[...],"uses_samples":[...],"rationale"}.
5. If a previous attempt failed to compile or failed the listen-back check, fix exactly what the message says and return the complete corrected module again.

# Walzer cheat-sheet (version-pinned; do not rely on memory of other languages)

"""


def system_prompt() -> str:
    return SYSTEM_HEADER + DIGEST.read_text()


BRIEF_HEADER = """Write a Walzer song for this brief.

Think about: (1) how the song honours the targets (BPM, key/Camelot relation, bars, mood), (2) which skills apply and how (arrangement arc, groove/swing, harmony, mix), (3) for remixes which slice assets anchor the track. Then output the two fenced blocks (js, then json).

BRIEF:
"""

REPAIR_HEADER = "Your previous answer failed. Fix it and return the complete corrected module (```js) and sidecar (```json).\n\n"


def brief_to_user(brief: dict) -> str:
    return BRIEF_HEADER + json.dumps(brief, ensure_ascii=False, indent=1)


def compile_error_message(err: str) -> str:
    return (REPAIR_HEADER + f"Compile error from the Walzer compiler:\n{err}\n\n"
            "Fix only what the error names (line number included) and return the complete song module + sidecar.")


def verdict_message(verdict: dict) -> str:
    lines = [f"- {c['name']}: {'PASS' if c['ok'] else 'FAIL'} — {c['detail']}" for c in verdict["checks"]]
    return (REPAIR_HEADER + "The song compiled and rendered, but the listen-back analysis of your own audio says:\n"
            + "\n".join(lines) + "\n\nAdjust the song to fix the FAIL items (keep what passed) and return the complete corrected module + sidecar.")
