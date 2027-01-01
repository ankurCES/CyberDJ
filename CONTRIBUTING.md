# Contributing to CyberDJ

Thank you for helping. Bug reports, ideas, documentation fixes and code are all welcome.

## Before you start

- **Found a bug or have an idea?** Search the [issues](https://github.com/ankurCES/CyberDJ/issues) first, then open one.
- **Planning a large change?** Open an issue before you write it, so we can agree on the approach.
- **Found a security problem?** Don't open an issue. Follow [SECURITY.md](SECURITY.md).

## Set up

Install the tools listed in the [README](README.md#install), then fork and clone the repository and run:

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
make ui
```

The `dev` extra includes PySide6, which is a large download. To work only on the auto DJ, install `-e .` and `pytest` instead.

To keep experiments away from your real library, give CyberDJ another data folder and port:

```sh
CYBERDJ_DATA_DIR=/tmp/cyberdj-dev .venv/bin/python -m app.studio.server --port 8790
```

Restart the server after changing Python. For changes in `studio-web/`, reload the page.

## Run the tests

```sh
.venv/bin/python -m pytest tests/test_studio.py     # the auto DJ: a few seconds, nothing else needed
make test                                           # everything
```

`make test` also covers the LLM song writer. Without the Walzer engine and the compiler in `engine-bridge/`, its engine
tests fail, whatever you changed. The [song writer guide](docs/llm-song-writer.md) explains how to build them. If your
change is only in the auto DJ, the first command is enough.

For Python, also run this on the files you touched:

```sh
uvx ruff check --select F,E9 path/to/file.py
```

## Where things live

| To change | Look in |
|---|---|
| How songs are heard: tempo, beat, key, groove | `app/studio/listen.py` |
| Voice separation, time-stretching and pitch | `app/studio/stems.py`, `native/stems.swift` |
| Drum styles, bass and vocal chops | `app/studio/groove.py` |
| Moods, song order, tempos and transitions | `app/studio/dj.py` |
| Songs, library and taste | `app/studio/crate.py` |
| YouTube | `app/ingest/playlist.py` |
| The page, the sound and the animation | `studio-web/app.js`, `sound.js`, `ascii.js` |

[SPEC.md, section 16](SPEC.md#16-studio-the-on-device-auto-dj) explains the design. [AGENTS.md](AGENTS.md) has more detailed
rules, and applies to coding agents as well as people.

## Ground rules

- **Music stays on the user's machine.** Nothing may upload, share or rehost it.
- **Never commit or attach copyrighted audio.** Tests make their own songs with `app/analysis/synth.py`.
- **Browser sign-ins are only for listing playlists.** Don't use them for downloads, log them or store them.
- **No cloud services in the auto DJ**, and nothing loaded from a CDN.
- **Keep it light.** Prefer the standard library and what is already installed. Explain any new dependency in the pull request.
- **Keep the spec true.** If you change how something works, update SPEC.md in the same pull request.

## Send a pull request

1. Create a branch from `main`.
2. Keep to one logical change, and add a test that fails without it.
3. Write commit messages in the [conventional](https://www.conventionalcommits.org) style, such as `fix: keep short clips from crashing the planner`.
4. For a visible change, include a screenshot. For a change you can hear, say what to listen for and with which mood.
5. If you used an AI assistant, check the result yourself. You are responsible for what you submit.

By contributing, you agree that your work is released under the [MIT license](LICENSE), and you agree to follow the
[code of conduct](CODE_OF_CONDUCT.md).
