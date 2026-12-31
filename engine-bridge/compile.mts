// CyberDJ engine-bridge: compiles a Walzer song module to Score v2 JSON + per-asset PCM.
//
//   node --experimental-strip-types compile.mts <song.music.js> --out <dir> [--samples-dir <dir>] [--fetch]
//
// Output (in <dir>):
//   score.json       prepared Score v2 (sample metadata resolved, missing-sample events dropped)
//   samples/<n>.f32  interleaved little-endian float32 PCM for each asset the score still names
//   manifest.json    { ok, assets:[{id, channels, sampleRate, frames, file}], warnings[], missing[], title, bpm, bars, tracks[] }
// On failure: prints {"ok":false,"error":"Line 3: ..."} on stdout, exit 2.
//
// The song may write `samples({ name: "slice_001.wav" }, "cyberdj://samples")` — the base is
// rewritten to a local HTTP server serving <samples-dir>, and the WAVs are loaded like any
// other Walzer sample. Asset ids in the manifest are the ids the engine's music_sample() wants.

import { readFile, writeFile, mkdir, rm } from "node:fs/promises";
import { readFileSync, existsSync, statSync } from "node:fs";
import { join, resolve, extname } from "node:path";
import { createServer } from "node:http";

import * as program from "../third_party/walzer/scripts/program.ts";

const argv = process.argv.slice(2);
const opt = (name: string) => {
  const i = argv.indexOf(`--${name}`);
  return i >= 0 ? argv[i + 1] : undefined;
};
const has = (name: string) => argv.includes(`--${name}`);
const songPath = argv.find((a) => !a.startsWith("--") && a !== opt("out") && a !== opt("samples-dir"));

if (!songPath) {
  console.log(JSON.stringify({ ok: false, error: "usage: compile.mts <song.music.js> --out <dir>" }));
  process.exit(2);
}
const outDir = resolve(opt("out") ?? "./bridge-out");
const samplesDir = opt("samples-dir") ? resolve(opt("samples-dir")!) : undefined;
const allowFetch = has("fetch");

function fail(error: unknown) {
  const message = error instanceof Error ? error.message : String(error);
  console.log(JSON.stringify({ ok: false, error: message }));
  process.exit(2);
}

const MIME: Record<string, string> = {
  ".wav": "audio/wav", ".flac": "audio/flac", ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".aif": "audio/aiff", ".aiff": "audio/aiff",
};

async function main() {
  let source = await readFile(songPath!, "utf8");
  let server: ReturnType<typeof createServer> | undefined;
  let baseUrl = "";
  if (samplesDir && existsSync(samplesDir)) {
    // Local HTTP server for remix slices. Only serves files inside samplesDir.
    server = createServer((req, res) => {
      try {
        const name = decodeURIComponent((req.url ?? "/").split("?")[0]).replace(/^\/+/, "");
        const file = resolve(join(samplesDir, name));
        if (!file.startsWith(samplesDir) || !existsSync(file) || !statSync(file).isFile()) {
          res.writeHead(404); res.end("not found"); return;
        }
        res.writeHead(200, { "content-type": MIME[extname(file).toLowerCase()] ?? "application/octet-stream", "content-length": statSync(file).size });
        res.end(readFileSync(file));
      } catch { res.writeHead(500); res.end("error"); }
    });
    await new Promise<void>((ok) => server!.listen(0, "127.0.0.1", ok));
    const port = (server.address() as { port: number }).port;
    baseUrl = `http://127.0.0.1:${port}/`;
    source = source.replaceAll("cyberdj://samples", baseUrl);
  }

  try {
    const compiled = await program.compileSong(source, { fetch: allowFetch });
    const loadFetch = allowFetch || !!samplesDir;   // our slices come from the local HTTP server
    const prepared = await program.nodePrepared(compiled, { fetch: loadFetch });
    const warnings: string[] = [...compiled.warnings];
    const missing = program.missingText(prepared, compiled, loadFetch);
    for (const m of missing) warnings.push(m);

    await rm(outDir, { recursive: true, force: true });
    await mkdir(join(outDir, "samples"), { recursive: true });
    await writeFile(join(outDir, "score.json"), JSON.stringify(prepared.score));

    const assets: any[] = [];
    for (const [id, pcm] of Object.entries(prepared.samples)) {
      const left = pcm.data, right = (pcm as any).right as Float32Array | undefined;
      const channels = right ? 2 : 1;
      const frames = left.length;
      const inter = new Float32Array(frames * channels);
      for (let i = 0; i < frames; i++) {
        inter[i * channels] = left[i]!;
        if (channels === 2) inter[i * channels + 1] = right![i]!;
      }
      const file = `samples/${assets.length}.f32`;
      await writeFile(join(outDir, file), Buffer.from(inter.buffer, inter.byteOffset, inter.byteLength));
      assets.push({ id, channels, sampleRate: pcm.sampleRate, frames, file });
    }

    const manifest = {
      ok: true, assets, warnings,
      title: prepared.score.title ?? "", bpm: prepared.score.bpm, bars: prepared.score.bars,
      seconds: prepared.score.seconds,
      tracks: prepared.score.tracks.map((t: any) => ({ name: t.name, intensity: t.intensity ?? 0 })),
    };
    await writeFile(join(outDir, "manifest.json"), JSON.stringify(manifest));
    console.log(JSON.stringify({ ok: true, manifest: join(outDir, "manifest.json") }));
  } finally {
    server?.close();
  }
}

main().catch(fail);
