import soundfile as sf

from app.analysis.slicing import make_slices


def test_make_slices_from_house(synth_dir, analyses, tmp_path):
    slices = make_slices(synth_dir / "house.wav", analyses["house"], tmp_path / "samples", max_slices=6, slice_bars=2)
    assert len(slices) >= 2
    for i, s in enumerate(slices):
        assert s["id"] == f"slice_{i + 1:03d}"
        f = tmp_path / "samples" / s["file"]
        assert f.exists()
        y, sr = sf.read(str(f))
        assert sr == 48000 and abs(len(y) / sr - (s["t1"] - s["t0"])) < 0.1
        assert s["rms_db"] < 0 and s["centroid_hz"] > 0
