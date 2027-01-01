# CyberDJ

[![License: MIT](https://img.shields.io/badge/license-MIT-ffd05a)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-8fd3ff)
![macOS, Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-c9b0ff)
![Runs on device, no API key](https://img.shields.io/badge/runs-on%20device%2C%20no%20API%20key-7fe7dc)
[![Contributions welcome](https://img.shields.io/badge/contributions-welcome-ff8a7a)](CONTRIBUTING.md)

**An auto DJ for your own playlists that runs on your Mac.** Bring in a YouTube playlist, pick any number of
songs or none, and press a mood. CyberDJ plays one continuous set: voices laid over other songs' music, tempos
ridden up or down to meet, and new drums, bass and vocal chops underneath.

![CyberDJ playing a four-song Party set, with Paper Lanterns sung over the music of Nightbus](docs/images/studio.webp)

[Install](#install) | [Use it](#use-it) | [How it works](#how-it-works) | [Privacy](#privacy-and-your-music) | [Contribute](#contributing)

## Install

You need a Mac with Apple silicon, [Homebrew](https://brew.sh) and Xcode's command line tools (`xcode-select --install`).

```sh
brew install uv ffmpeg deno
git clone https://github.com/ankurCES/CyberDJ.git && cd CyberDJ
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e .
make ui
```

CyberDJ opens in your browser at <http://localhost:8777>. ffmpeg decodes audio, and deno lets yt-dlp read YouTube.

Linux is untested. The app should run there with a simpler way of separating voices, because the neural voice
isolator is part of macOS.

## Use it

**1. Add songs.** Paste a playlist link, choose *Use my YouTube playlists*, or drop in audio files. Each song takes
about ten seconds to learn, and you can start as soon as the first is ready.

**2. Press a mood.** Party, Late night, Chill or Workout. One song becomes a remix, two a mashup, more a full set. Pick
nothing and CyberDJ chooses up to six songs that suit the mood.

![A two-song Late night mashup that trades voices between Salt Flats and Slow Ferry](docs/images/studio-mashup.webp)

**3. Change it while it plays.** Every song is a colour of tape. Click a strip to mute or unmute that part of the set.

![The timeline: voice, music, old drums, new beat, new bass and voice chops for each part of the set](docs/images/studio-timeline.webp)

Tap the pads to rewrite the beat, move Swing, Pump and Voice echo, or ask for a new beat, bass and chops.

![The beat pads for a Bhangra beat, beside the Swing, Pump, Voice echo and Tempo controls](docs/images/studio-beat.webp)

**4. Keep it.** *Save as WAV* writes the whole set to a file. *More like this* and *Less like this* teach CyberDJ which
beats you enjoy.

## How it works

| Step | What happens | Time on an M4 |
|---|---|---|
| Listen | Finds tempo, beats, downbeat, key, tuning, swing, micro-timing and a 16-step groove profile | about 1 s a song |
| Separate | macOS's own voice isolator lifts out the singer, and the sung pitch is tracked | about 6 s a song |
| Plan | Chooses song order, tempos, key shifts, which voice goes over which music, and the transitions | 0.1 s for six songs |
| Render | Stretches and re-pitches only the parts about to play | under 1 s to first sound |
| Twist | Breeds drums from a style that suits the song, then adds bass and vocal chops | instant |

- **Pairing** scores harmony, tempo and rhythm together, so a voice lands on music that fits it.
- **Groove** is scored too. Listeners report the most urge to move at medium syncopation, so beats aim for that and for
  locking with the original drums.
- **Songs still sound like themselves.** Tempo bends by at most about 25% and pitch by 4 semitones.
- **The flying characters are the music.** Each sung note streaks past at its own pitch and each drum hit bursts. The
  renderer is a small WebGL2 version of [gen-ascii-game](https://github.com/ankurCES/gen-ascii-game).

The full design, with its research sources, is in [SPEC.md, section 16](SPEC.md#16-studio-the-on-device-auto-dj).

## Privacy and your music

- Analysis, separation, mixing and playback all happen on your machine. The only network use is YouTube.
- There is no Google login. If you choose *Use my YouTube playlists*, yt-dlp reads the YouTube session of a browser you
  are already signed in to, only to list your playlists. Songs are downloaded without it, and CyberDJ remembers only
  the browser's name. Chrome may ask for your Keychain password, and Safari needs Full Disk Access for your terminal.
- Your library is in `~/Library/Application Support/CyberDJ`.
- CyberDJ is for personal use. Music belongs to its rights holders, and you are responsible for following YouTube's
  terms and for what you do with a saved mix.

## The LLM song writer

The repository also holds the earlier CyberDJ, a desktop app in which an LLM writes and remixes songs as
[Walzer](https://github.com/DominikScholz/walzer) code. It starts with `make ui-llm` and has its own
[setup and guide](docs/llm-song-writer.md).

## Project layout

| Path | What it is |
|---|---|
| `app/studio/` | The auto DJ: listening, separation, beat making, planning and the local server |
| `studio-web/` | The page: interface, sound and ASCII stage |
| `native/stems.swift` | The voice isolator helper, compiled on first use |
| `app/ingest/` | YouTube playlists and audio |
| `app/`, `ui-web/`, `engine-bridge/` | The LLM song writer |
| `tests/` | Tests for both apps |

## Contributing

Bug reports, ideas and pull requests are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md), which covers setup, tests
and ground rules. Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md). Please report security
problems [privately](SECURITY.md).

## License

[MIT](LICENSE). The ASCII renderer is adapted from gen-ascii-game, and the song writer uses Walzer; both are MIT licensed.

**Topics:**
[auto-dj](https://github.com/topics/auto-dj),
[mashup](https://github.com/topics/mashup),
[remix](https://github.com/topics/remix),
[beat-detection](https://github.com/topics/beat-detection),
[music-information-retrieval](https://github.com/topics/music-information-retrieval),
[music-generation](https://github.com/topics/music-generation),
[web-audio-api](https://github.com/topics/web-audio-api),
[webgl2](https://github.com/topics/webgl2),
[ascii-art](https://github.com/topics/ascii-art),
[yt-dlp](https://github.com/topics/yt-dlp)
