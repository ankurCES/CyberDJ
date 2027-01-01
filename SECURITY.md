# Security policy

## Report a vulnerability

Please don't open a public issue. Use the [private report form](https://github.com/ankurCES/CyberDJ/security/advisories/new)
and include what you found, how to reproduce it and what it could let someone do.

If the form isn't available, open an issue that says only that you have a security report, without details, and a
maintainer will arrange a private way to talk.

There is no bug bounty and no guaranteed response time, but security reports come first.

## Supported versions

Fixes go into the latest code on `main`. Older versions don't get separate updates.

## What matters most

CyberDJ runs a small web server on your own computer and can use your browser's YouTube session, so these are the
most valuable things to report:

- A website or another computer being able to reach the local server. It should answer only requests addressed to
  localhost, and only accept changes from its own page.
- YouTube cookies being logged, stored, or used for anything except listing playlists.
- A crafted link, playlist or audio file that runs commands, or reads or writes files outside CyberDJ's data folder.
- API keys from `.env` appearing in logs or output.

Vulnerabilities in yt-dlp, ffmpeg or other dependencies are best reported to those projects. Do tell us if CyberDJ makes
one easier to exploit.
