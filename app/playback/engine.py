"""ctypes binding for the Walzer native engine (native/music_engine.h).

The ONLY place ctypes may appear (AGENTS.md). All calls on one handle must be
serialised by the caller (one owner thread — see transport.py).
"""
from __future__ import annotations

import ctypes
import os
import threading
from pathlib import Path
from typing import Optional

import numpy as np

_SENTINEL = object()
_F32P = ctypes.POINTER(ctypes.c_float)


class WalzerError(RuntimeError):
    pass


def find_library() -> str:
    env = os.environ.get("CYBERDJ_WALZER_LIB")
    if env and Path(env).exists():
        return env
    root = Path(__file__).resolve().parents[2]
    for rel in ("third_party/walzer/target/release/libwalzer.dylib",
                "third_party/walzer/target/release/libwalzer.so",
                "native/libwalzer.dylib", "native/libwalzer.so"):
        p = root / rel
        if p.exists():
            return str(p)
    raise WalzerError(
        "Walzer native library not found — build it with scripts/build-walzer.sh "
        "or set CYBERDJ_WALZER_LIB")


_LIB: Optional[ctypes.CDLL] = None
_LIB_LOCK = threading.Lock()


def _lib() -> ctypes.CDLL:
    global _LIB
    with _LIB_LOCK:
        if _LIB is None:
            lib = ctypes.CDLL(find_library())
            lib.music_new.restype = ctypes.c_void_p
            lib.music_destroy.argtypes = [ctypes.c_void_p]
            lib.music_sample.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t,
                                         ctypes.c_float, _F32P, _F32P, ctypes.c_size_t]
            lib.music_sample.restype = ctypes.c_int32
            lib.music_load.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_double]
            lib.music_load.restype = ctypes.c_int32
            lib.music_load_live.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p,
                                            ctypes.c_size_t, ctypes.c_double]
            lib.music_load_live.restype = ctypes.c_int32
            lib.music_render.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
            lib.music_render.restype = _F32P
            lib.music_intensity.argtypes = [ctypes.c_void_p, ctypes.c_float]
            lib.music_track_trim.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_float]
            lib.music_seek.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double]
            lib.music_cut.argtypes = [ctypes.c_void_p, ctypes.c_double]
            lib.music_jump.argtypes = [ctypes.c_void_p, ctypes.c_double]
            lib.music_fade_voices.argtypes = [ctypes.c_void_p]
            lib.music_active_voices.argtypes = [ctypes.c_void_p]
            lib.music_active_voices.restype = ctypes.c_uint32
            lib.music_position.argtypes = [ctypes.c_void_p]
            lib.music_position.restype = ctypes.c_double
            lib.music_frame.argtypes = [ctypes.c_void_p]
            lib.music_frame.restype = ctypes.c_double
            lib.music_loop_count.argtypes = [ctypes.c_void_p]
            lib.music_loop_count.restype = ctypes.c_double
            lib.music_looping.argtypes = [ctypes.c_void_p]
            lib.music_looping.restype = ctypes.c_int32
            lib.music_loop_seconds.argtypes = [ctypes.c_void_p]
            lib.music_loop_seconds.restype = ctypes.c_double
            lib.music_version.argtypes = [ctypes.c_void_p]
            lib.music_version.restype = ctypes.c_uint32
            lib.music_ended.argtypes = [ctypes.c_void_p]
            lib.music_ended.restype = ctypes.c_int32
            lib.music_finish_after.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double]
            lib.music_error_ptr.argtypes = [ctypes.c_void_p]
            lib.music_error_ptr.restype = ctypes.POINTER(ctypes.c_uint8)
            lib.music_error_len.argtypes = [ctypes.c_void_p]
            lib.music_error_len.restype = ctypes.c_size_t
            _LIB = lib
        return _LIB


class WalzerEngine:
    """One engine handle. Own it from one thread at a time."""

    MAX_CHUNK = 4096

    def __init__(self, sample_rate: float = 48000.0):
        self._lib = _lib()
        self.sample_rate = float(sample_rate)
        self._h = self._lib.music_new()
        if not self._h:
            raise WalzerError("music_new() returned NULL")

    # -- lifecycle -------------------------------------------------------
    def close(self) -> None:
        if getattr(self, "_h", None):
            self._lib.music_destroy(self._h)
            self._h = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def _error_text(self) -> str:
        n = self._lib.music_error_len(self._h)
        if not n:
            return ""
        p = self._lib.music_error_ptr(self._h)
        return ctypes.string_at(p, n).decode("utf-8", "replace")

    # -- loading ---------------------------------------------------------
    def stage_sample(self, asset_id: str, left: np.ndarray, right: Optional[np.ndarray] = None,
                     sample_rate: float = 48000.0) -> None:
        left = np.ascontiguousarray(left, dtype=np.float32)
        rp = None
        if right is not None:
            right = np.ascontiguousarray(right, dtype=np.float32)
            if len(right) != len(left):
                raise ValueError("left/right length mismatch")
            rp = right.ctypes.data_as(_F32P)
        rc = self._lib.music_sample(self._h, asset_id.encode("utf-8"), len(asset_id.encode("utf-8")),
                                    ctypes.c_float(sample_rate),
                                    left.ctypes.data_as(_F32P), rp, ctypes.c_size_t(len(left)))
        if rc != 0:
            raise WalzerError(f"music_sample({asset_id!r}) failed ({rc}): {self._error_text()}")

    def load(self, score_json: str | bytes) -> None:
        if isinstance(score_json, str):
            score_json = score_json.encode("utf-8")
        rc = self._lib.music_load(self._h, score_json, len(score_json), self.sample_rate)
        if rc != 0:
            raise WalzerError(f"music_load failed ({rc}): {self._error_text()}")

    def load_live(self, source: "WalzerEngine", score_json: str | bytes) -> None:
        if isinstance(score_json, str):
            score_json = score_json.encode("utf-8")
        rc = self._lib.music_load_live(self._h, source._h, score_json, len(score_json), self.sample_rate)
        if rc != 0:
            raise WalzerError(f"music_load_live failed ({rc}): {self._error_text()}")

    # -- rendering -------------------------------------------------------
    def render(self, frames: int) -> np.ndarray:
        """Pull `frames` (1..4096) interleaved stereo f32 frames as a (frames, 2) copy."""
        if not (1 <= frames <= self.MAX_CHUNK):
            raise ValueError(f"frames must be 1..{self.MAX_CHUNK}")
        p = self._lib.music_render(self._h, frames)
        if not p:
            raise WalzerError("music_render returned NULL")
        buf = np.ctypeslib.as_array(p, shape=(frames * 2,))
        return buf.reshape(frames, 2).copy()

    def render_seconds(self, seconds: float) -> np.ndarray:
        total = int(round(seconds * self.sample_rate))
        out = np.empty((total, 2), dtype=np.float32)
        pos = 0
        while pos < total:
            n = min(self.MAX_CHUNK, total - pos)
            out[pos:pos + n] = self.render(n)
            pos += n
        return out

    def render_to_wav(self, path: str, loops: float = 1, tail: float = 2.0,
                      intensity: float = 1.0) -> int:
        """Offline render: `loops` passes (0 = whole one-shot / loops) + ring-out `tail` s."""
        import soundfile as sf
        self.set_intensity(intensity)
        self.finish_after(loops, tail)
        chunks = []
        while not self.ended():
            chunks.append(self.render(self.MAX_CHUNK))
        audio = np.concatenate(chunks, axis=0) if chunks else np.zeros((0, 2), np.float32)
        sf.write(path, audio, int(self.sample_rate), subtype="FLOAT")
        return len(audio)

    # -- live control ------------------------------------------------------
    def set_intensity(self, value: float) -> None:
        self._lib.music_intensity(self._h, ctypes.c_float(max(0.0, min(1.0, value))))

    def set_track_trim(self, index: int, value: float) -> None:
        self._lib.music_track_trim(self._h, index, ctypes.c_float(max(0.0, min(4.0, value))))

    def seek(self, frame: float, first_event: float = 0.0) -> None:
        self._lib.music_seek(self._h, float(frame), float(first_event))

    def cut(self, frame: float) -> None:
        self._lib.music_cut(self._h, float(frame))

    def jump(self, frame: float) -> None:
        self._lib.music_jump(self._h, float(frame))

    def fade_voices(self) -> None:
        self._lib.music_fade_voices(self._h)

    def finish_after(self, loops: float, tail: float) -> None:
        self._lib.music_finish_after(self._h, float(loops), float(tail))

    # -- state ---------------------------------------------------------------
    @property
    def position(self) -> float:
        return self._lib.music_position(self._h)

    @property
    def frame(self) -> float:
        return self._lib.music_frame(self._h)

    @property
    def loop_count(self) -> float:
        return self._lib.music_loop_count(self._h)

    @property
    def looping(self) -> bool:
        return bool(self._lib.music_looping(self._h))

    @property
    def loop_seconds(self) -> float:
        return self._lib.music_loop_seconds(self._h)

    @property
    def version(self) -> int:
        return self._lib.music_version(self._h)

    @property
    def active_voices(self) -> int:
        return self._lib.music_active_voices(self._h)

    def ended(self) -> bool:
        return bool(self._lib.music_ended(self._h))
