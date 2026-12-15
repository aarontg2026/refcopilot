from refcopilot.analysis.harmony import Key, suggest_progressions, too_close
from refcopilot.analysis.melody import Note, too_similar


def test_progression_guard_blocks_exact_rotated_and_near_copies():
    ref = ["i", "i", "VI", "VI", "III", "III", "VII", "VII"]
    assert too_close(["i", "VI", "III", "VII"], ref)
    assert too_close(["III", "VII", "i", "VI"], ref)          # rotation
    assert too_close(["i", "VI", "III", "iv"], ref)           # one chord changed
    assert not too_close(["i", "iv", "VI", "V"], ref)


def test_suggestions_never_return_the_reference_loop():
    ref = ["i", "VI", "III", "VII"]
    for misread in (ref, ["i", "i", "VI", "VI", "III", "III", "IV", "VII"]):
        ideas = suggest_progressions(Key(9, "minor", 1.0), misread, 2.0, {})
        assert ideas
        for idea in ideas:
            assert not too_close(idea.numerals, ref), idea.numerals
        for a in ideas:
            for b in ideas:
                if a is not b:
                    assert not too_close(a.numerals, b.numerals)


def test_melody_guard_rejects_same_contour():
    ref = [Note(p, i * 0.5, 0.5) for i, p in enumerate([69, 72, 76, 74, 72, 71, 69, 76])]
    transposed = [Note(p + 5, i * 0.5 + 3, 0.5) for i, p in enumerate([69, 72, 76, 74, 72])]
    assert too_similar(transposed, ref)
    different = [Note(p, i * 0.75, 0.5) for i, p in enumerate([60, 62, 60, 67, 65, 64])]
    assert not too_similar(different, ref)
