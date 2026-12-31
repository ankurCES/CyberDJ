"""Python side of the Node compile bridge (engine-bridge/compile.mts)."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "engine-bridge" / "compile.mts"


@dataclass
class CompiledSong:
    score: dict
    out_dir: Path
    manifest: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def staged_samples(self):
        """Yield (asset_id, left, right|None, sample_rate) for every asset."""
        for a in self.manifest.get("assets", []):
            raw = np.fromfile(self.out_dir / a["file"], dtype="<f4")
            if a["channels"] == 2:
                raw = raw.reshape(-1, 2)
                yield a["id"], raw[:, 0].copy(), raw[:, 1].copy(), a["sampleRate"]
            else:
                yield a["id"], raw.copy(), None, a["sampleRate"]


class BridgeError(RuntimeError):
    pass


def compile_song(song_path: str | Path, samples_dir: str | Path | None = None,
                 out_dir: str | Path | None = None, timeout: float = 30.0,
                 fetch: bool = False) -> CompiledSong:
    """Compile a Walzer song module. Raises BridgeError with the line-numbered message."""
    tmp = None
    if out_dir is None:
        tmp = tempfile.mkdtemp(prefix="cyberdj-compile-")
        out_dir = tmp
    out_dir = Path(out_dir).resolve()
    song_path = Path(song_path).resolve()
    samples_dir = Path(samples_dir).resolve() if samples_dir else None
    cmd = ["npx", "--no-install", "tsx", str(BRIDGE), str(song_path), "--out", str(out_dir)]
    if samples_dir:
        cmd += ["--samples-dir", str(samples_dir)]
    if fetch:
        cmd.append("--fetch")
    try:
        proc = subprocess.run(cmd, cwd=ROOT / "engine-bridge", capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise BridgeError(f"compile timed out after {timeout}s") from e
    # The sidecar prints one JSON line on stdout as its verdict.
    verdict = None
    for line in reversed(proc.stdout.strip().splitlines()):
        try:
            verdict = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    if not verdict:
        raise BridgeError(((proc.stderr or proc.stdout) or "compile bridge produced no output")[-800:])
    if not verdict.get("ok"):
        raise BridgeError(verdict.get("error", "unknown compile error"))
    manifest = json.loads(Path(verdict["manifest"]).read_text())
    score = json.loads((out_dir / "score.json").read_text())
    return CompiledSong(score=score, out_dir=out_dir, manifest=manifest, warnings=manifest.get("warnings", []))
