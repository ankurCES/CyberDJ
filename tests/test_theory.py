from app.musicbrain.theory import (compatible, euclid, format_camelot, mood_quadrant,
                                   neighbours, parse_camelot, relationship)


def test_camelot_parse_and_format():
    assert parse_camelot("8a") == (8, "A")
    assert parse_camelot("12B") == (12, "B")
    assert format_camelot(13, "a") == "1A"
    assert format_camelot(0, "b") == "12B"


def test_relationships():
    assert relationship("8A", "8A") == "same_key"
    assert relationship("8A", "8B") == "relative"      # A minor ↔ C major
    assert relationship("8A", "9A") == "adjacent"      # +1
    assert relationship("8A", "7A") == "adjacent"      # −1
    assert relationship("8A", "10A") == "energy_jump"  # +2
    assert relationship("8A", "11A") == "clash"
    assert relationship("12A", "1A") == "adjacent"     # wheel wraps


def test_compatibility():
    assert compatible("8A", "8A") and compatible("8A", "8B")
    assert compatible("8A", "9A") and compatible("8A", "7A")
    assert not compatible("8A", "10A")
    assert compatible("8A", "10A", allow_energy_jump=True)
    assert not compatible("8A", "11A", allow_energy_jump=True)


def test_neighbours():
    assert set(neighbours("8A")) == {"8A", "9A", "7A", "8B"}


def test_mood_quadrants():
    assert mood_quadrant(0.6, 0.6) == "euphoric"
    assert mood_quadrant(0.6, -0.5) == "content"
    assert mood_quadrant(-0.6, 0.6) == "angry_dark"
    assert mood_quadrant(-0.6, -0.5) == "melancholic"


def test_euclid_patterns():
    assert euclid(3, 8) == "x..x..x."
    assert euclid(4, 16) == "x...x...x...x..."
    assert euclid(5, 16).count("x") == 5 and len(euclid(5, 16)) == 16
    assert euclid(3, 8, 2) != euclid(3, 8)


def test_key_from_chord_symbols():
    from app.musicbrain.chords import chord_symbols, key_from_chords
    assert chord_symbols('const prog = "<Am F C G>"; chord(prog)') == ["Am", "F", "C", "G"]
    assert key_from_chords('const prog = "<Am F C G>"; chord(prog)')["camelot"] == "8A"
    assert key_from_chords('chord("<Am Am Fmaj7 G>")')["camelot"] == "8A"
    assert key_from_chords('chord("<Dm7 G7 Cmaj7>")')["camelot"] == "8B"     # ii–V–I → C major
    assert key_from_chords('chord("<Em C G D>")')["camelot"] == "9A"          # first-chord tonic → E minor
    assert key_from_chords('const a = "<Am F>"; sound("bd*4")') is not None
    assert key_from_chords('sound("bd*4")') is None                           # no chords
    assert key_from_chords('note("e4 g4 a4")') is None                        # notes are lowercase, not chords
