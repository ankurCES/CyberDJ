import math
import re

import pytest


def _bpm_close(got, target, tol=0.02):
    return any(abs(got * k - target) / target <= tol for k in (0.5, 1, 2))


def test_house_ground_truth(analyses):
    a = analyses["house"]
    assert a["schema"] == "cyberdj.analysis/1"
    assert _bpm_close(a["tempo"]["folded_bpm"], 124)
    assert a["key"]["tonic"] == "A" and a["key"]["mode"] == "minor"
    assert a["key"]["camelot"] == "8A"
    assert a["swing_estimate"] < 0.15            # straight 4/4
    assert 70 < a["tempo"]["folded_bpm"] < 140
    assert a["tempo"]["confidence"] > 0.5


def test_boombap_ground_truth(analyses):
    a = analyses["boombap"]
    assert _bpm_close(a["tempo"]["folded_bpm"], 88)
    assert a["key"]["tonic"] == "E" and a["key"]["mode"] == "minor"
    assert a["key"]["camelot"] == "9A"
    assert a["swing_estimate"] > 0.2             # synthetic swing 0.3


def test_pop_major_ground_truth(analyses):
    a = analyses["pop"]
    assert _bpm_close(a["tempo"]["folded_bpm"], 100)
    assert a["key"]["tonic"] == "C" and a["key"]["mode"] == "major"
    assert a["key"]["camelot"] == "8B"
    assert a["mood_estimate"]["valence"] > 0


def test_structure_and_loudness_fields(analyses):
    for name in ("house", "boombap", "pop", "odd"):
        a = analyses[name]
        secs = a["sections"]
        assert secs and secs[0]["start_s"] == 0.0
        assert abs(secs[-1]["end_s"] - a["duration_s"]) < 0.5
        assert all(s["label"] in ("intro", "verse", "drop", "breakdown", "outro", "main") for s in secs)
        assert -50 < a["energy"]["lufs_est"] < 0
        assert a["beats"]["times_s"] and a["beats"]["downbeats_s"]
        assert len(a["key"]["chroma_mean"]) == 12
        assert len(a["timbre"]["mfcc_mean"]) == 13
        assert a["chord_hints"] and re.match(r"^[A-G][b#]?(maj|min|m)?$", a["chord_hints"][0]["chord"])


def test_chord_hints_match_diatonic_set(analyses):
    # synthetic pop is C–G–Am–F; hints should be drawn from that set (+ relative spellings)
    chords = {h["chord"] for h in analyses["pop"]["chord_hints"]}
    assert chords & {"C", "G", "Am", "Amin", "F"}
