"""The studio: listening, warping, auto DJ, crate, playlist links and the local server. No network, no neural isolator."""
import io
import json
import threading
import urllib.error
import urllib.request

import numpy as np
import pytest
import soundfile as sf

from app.ingest import playlist
from app.ingest.youtube import IngestError
from app.studio import crate as crate_mod
from app.studio import dj, server, stems
from app.studio.crate import Crate
from app.studio.listen import listen, listen_voice, syncopation

SR = stems.SR
SPECS = {"house": (124, "A minor"), "boombap": (88, "E minor"), "pop": (100, "C major")}


@pytest.fixture(scope="session")
def songs(synth_dir, tmp_path_factory):
    """Three songs as the crate would describe them. Two sing (a sine on chord notes, two bars in four); pop does not."""
    d, out = tmp_path_factory.mktemp("songs"), {}
    for name, (bpm, _) in SPECS.items():
        bed = synth_dir / f"{name}.wav"
        a = listen(bed)
        t = np.arange(int(24 * SR)) / SR
        on = (t * bpm / 60 % 16 < 8) & (t * bpm / 60 % 2 < 1.6)
        hz = {"house": 220, "boombap": 164.81, "pop": 261.63}[name] * np.where(t * bpm / 60 % 4 < 2, 1, 1.5)
        voice = .3 * on * np.sin(2 * np.pi * np.cumsum(hz) / SR) * (name != "pop")
        sf.write(d / f"{name}.flac", np.stack([voice, voice], 1), SR)
        out[name] = {**a, "id": name, "title": name, "state": "ready", "audio": str(bed), "bed_file": str(d / f"{name}-bed.flac"),
                     "voice_file": str(d / f"{name}.flac"), "voice": listen_voice(d / f"{name}.flac", bed, a)}
        y, sr = sf.read(bed)
        from scipy.signal import resample_poly
        sf.write(out[name]["bed_file"], resample_poly(y, SR, sr), SR)
    return out


@pytest.mark.parametrize("name", SPECS)
def test_hears_tempo_beat_and_key(songs, name):
    t, (bpm, key) = songs[name], SPECS[name]
    beat = 60 / bpm
    beats = np.array(t["beats"])
    off = (beats + beat / 2) % beat - beat / 2
    assert abs(t["bpm"] - bpm) < .1
    assert np.abs(off).max() < .015
    assert round(beats[t["phase"]] / beat) % 4 == 0                 # the one is the one
    assert f"{t['key']['tonic']} {t['key']['mode']}" == key


def test_hears_the_singer(songs):
    assert dj.Song(songs["house"]).sings and not dj.Song(songs["pop"]).sings
    sung = {round(m) for m in songs["house"]["voice"]["midi"] if m > 0}
    assert sung and sung <= {57, 64}                                # A3 and E4, nothing invented


def test_syncopation_ranks_rhythms():
    four, tresillo, clave = ([int(c) for c in s] for s in ("1000100010001000", "1001001010010010", "1001001000101000"))
    assert syncopation(four) == 0 < syncopation(tresillo)
    assert syncopation(clave) > 0


def test_warp_lands_beats_and_pitch():
    """A click track at 120 follows a ramp to 90 BPM within 3 ms; a 440 Hz tone goes up two semitones and keeps its length."""
    src = np.arange(17) * .5
    dst = np.r_[0, np.cumsum(60 / np.linspace(120, 90, 16))]
    y = np.zeros((int(9 * SR), 2), np.float32)
    for b in src:
        y[int(b * SR):int(b * SR) + 200] = np.hanning(200)[:, None]
    out = np.abs(stems.warp(y, src, dst)[:, 0])
    for b in dst[1:-1]:
        a = int((b - .05) * SR)
        assert abs((a + out[a:a + int(.1 * SR)].argmax()) / SR - b - 100 / SR) < .003
    tone = np.sin(2 * np.pi * 440 * np.arange(9 * SR) / SR).astype(np.float32)[:, None].repeat(2, 1)
    up = stems.warp(tone, src, src * .9, 2)
    assert abs(len(up) / SR - 8 * .9 - .04) < .001
    mid = up[SR:5 * SR, 0]
    power = np.abs(np.fft.rfft(mid * np.hanning(len(mid)))) ** 2
    hz = np.arange(len(power)) * SR / len(mid)
    assert abs(hz[power.argmax()] - 440 * 2 ** (2 / 12)) < .5
    assert power[abs(hz - 440 * 2 ** (2 / 12)) < 5].sum() > .999 * power.sum()      # still one clean tone, no phasiness


@pytest.mark.parametrize("mood", dj.MOODS)
@pytest.mark.parametrize("count", (1, 2, 3, 7))
def test_auto_dj_plans_a_playable_set(songs, mood, count):
    every = list(songs.values())
    ts = [{**every[i % 3], "id": f"s{i}"} for i in range(count)]
    p = dj.plan(ts, mood)
    grid, secs = np.array(p["grid"]), p["sections"]
    assert {s["id"] for s in p["songs"]} == {t["id"] for t in ts}                   # nobody is left out
    assert {x["song"] for s in secs for x in (s["voice"], s["music"])} == set(range(count))
    assert (np.diff(grid) > .2).all()
    assert [s["beat"] for s in secs] == np.cumsum([0] + [s["bars"] * 4 for s in secs[:-1]]).tolist()
    assert len(grid) == secs[-1]["beat"] + secs[-1]["bars"] * 4 + 1
    for s in p["songs"]:
        assert .79 < s["to"] / s["bpm"] < 1.26 and abs(s["shift"]) <= 4             # still sounds like the song
    for s in secs:
        if "voice" in s["on"]:
            assert dj.Song(ts[int(p["songs"][s["voice"]["song"]]["id"][1:])]).sings  # an instrumental never "sings"
    json.dumps(dj.public(p))


def test_tempo_push_and_twist(songs):
    ts = [songs["house"], songs["pop"]]
    a, b = dj.plan(ts, "party"), dj.plan(ts, "party", push=1.05)
    assert abs(b["songs"][0]["to"] / a["songs"][0]["to"] - 1.05) < .005
    grid, drums = list(a["grid"]), json.dumps(a["beats"])
    dj.twist(a, 1)
    assert json.dumps(a["beats"]) != drums and a["grid"] == grid    # new parts, same audio


def test_beats_keep_the_floor(songs):
    for mood in dj.MOODS:
        for b in dj.plan(list(songs.values()), mood)["beats"]:
            assert b["kick"][0] > .5 and max(b["snare"]) > .5
            assert all(0 <= v <= 1 for r in ("kick", "snare", "hat", "perc") for v in b[r] + b["fill"][r])
            assert all(-.2 <= x <= .6 for x in b["late"])


def test_links():
    good = {"youtube.com/playlist?list=PLabc123&si=x": "https://www.youtube.com/playlist?list=PLabc123",
            "https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RDdQw4w9WgXcQ": "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=RDdQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ?t=3": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}
    for text, url in good.items():
        assert playlist.clean_url(text) == url
    for bad in ("https://evil.example/playlist?list=PLabc123", "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
                "file:///etc/passwd", "--exec=x", "https://youtube.com/"):
        with pytest.raises(IngestError):
            playlist.clean_url(bad)


def test_sign_in_is_used_to_list_and_never_to_download(monkeypatch, tmp_path):
    calls = []

    def run(cmd, **_):
        calls.append(cmd)
        (tmp_path / "audio.m4a").write_bytes(b"x")
        rows = [{"id": "a" * 11, "title": "Song", "duration": 200}, {"id": "b" * 11, "title": "Hour mix", "duration": 3600}]
        return type("P", (), {"returncode": 0, "stderr": "", "stdout": json.dumps({"_type": "playlist", "title": "Mine", "entries": rows, "playlist_count": 60})})
    monkeypatch.setattr(playlist.subprocess, "run", run)
    got = playlist.tracks("https://www.youtube.com/playlist?list=LL", "safari")
    assert [t["title"] for t in got["tracks"]] == ["Song"] and got["next"] == 26
    playlist.fetch_audio("a" * 11, tmp_path)
    assert "--cookies-from-browser" in calls[0] and "--cookies-from-browser" not in calls[1]


def test_a_refused_download_is_tried_again(monkeypatch, tmp_path):
    answers = [(1, "HTTP Error 403: Forbidden"), (0, ""), (1, "ERROR: Video unavailable. This video is not available")]
    naps = []

    def run(cmd, **_):
        code, err = answers.pop(0)
        if code == 0:
            (tmp_path / "audio.m4a").write_bytes(b"x")
        return type("P", (), {"returncode": code, "stderr": err, "stdout": ""})
    monkeypatch.setattr(playlist.subprocess, "run", run)
    monkeypatch.setattr(playlist.time, "sleep", naps.append)
    assert playlist.fetch_audio("a" * 11, tmp_path).name == "audio.m4a" and naps == [2]
    with pytest.raises(IngestError, match="doesn't offer"):         # gone is gone: no second try
        playlist.fetch_audio("a" * 11, tmp_path)
    assert not answers and naps == [2]


def test_crate_listens_remembers_and_cleans_up(monkeypatch, tmp_path, synth_dir):
    monkeypatch.setattr(stems, "_isolator", lambda: None)           # the plain fallback works on any machine
    c = Crate(tmp_path, legacy=False)
    with pytest.raises(ValueError):
        c.add_file("notes.txt", b"hello")
    t = c.add_file("My Song.wav", (synth_dir / "house.wav").read_bytes())
    c.cpu.submit(lambda: None).result(timeout=60)
    assert t["state"] == "ready" and c.describe_taste()["songs"] == 1
    assert Crate(tmp_path, legacy=False).rows() == c.rows()         # survives a restart
    c.remove(t["id"])
    assert not list(tmp_path.glob("file-*"))

    gate = threading.Event()                                        # removed while it downloads: nothing stays behind

    def slow(vid, folder):
        gate.wait(10)
        folder.mkdir(exist_ok=True)                                 # as yt-dlp does
        (folder / "audio.m4a").write_bytes(b"x")
        return folder / "audio.m4a"
    monkeypatch.setattr(crate_mod.playlist, "fetch_audio", slow)
    c.add([{"id": "c" * 11, "title": "Late"}])
    c.remove("c" * 11)
    gate.set()
    c.net.shutdown(wait=True)
    assert not (tmp_path / ("c" * 11)).exists()


@pytest.fixture()
def site(songs, monkeypatch, tmp_path):
    monkeypatch.setenv("CYBERDJ_DATA_DIR", str(tmp_path))
    c = Crate(tmp_path / "crate", legacy=False)
    c.tracks.update(songs)
    httpd, url = server.serve(0, server.Studio(c))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def ask(path, body=None, **headers):
        r = urllib.request.Request(url + path, None if body is None else json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(r, timeout=60) as x:
                return x.status, x.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    yield ask
    httpd.shutdown()
    httpd.server_close()


def test_server_mixes_and_serves_clips(site):
    code, body = site("api/mix", {"mood": "party", "ids": ["house", "boombap"]}, **{"X-CyberDJ": "1"})
    mix = json.loads(body)
    assert code == 200 and len(mix["songs"]) == 2
    i, sec = next((i, s) for i, s in enumerate(mix["sections"]) if {"voice", "drums"} <= set(s["on"]))
    length = mix["grid"][sec["beat"] + sec["bars"] * 4] - mix["grid"][sec["beat"]]
    for lane in ("voice", "music", "drums"):
        code, wav = site(f"clip/{mix['id']}/{i}/{lane}.wav")
        y, sr = sf.read(io.BytesIO(wav))
        assert code == 200 and abs(len(y) / sr - length - .04) < .001 and .01 < np.abs(y).max() <= 1
    assert site(f"clip/{mix['id']}/99/voice.wav")[0] == 404


def test_server_only_answers_its_own_page(site):
    mine = {"X-CyberDJ": "1"}
    assert site("")[0] == site("api/state")[0] == 200
    assert site("api/state", Host="evil.example")[0] == 403         # DNS rebinding
    assert site("api/mix", {"mood": "party"})[0] == 403             # a form on another site
    assert site("../app/paths.py")[0] == site("%2e%2e/app/paths.py")[0] == 404
    assert site("api/mix", {"mood": "nope"}, **mine)[0] == 400
    assert site("api/__init__", {}, **mine)[0] == 404
    assert site("api/remove", {"id": "../../x"}, **mine)[0] == 200
