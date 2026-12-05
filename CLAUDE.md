# birdnest

Flask site for Conference of the Birds (deployed at birdsconferring.fly.dev).

## Running locally

- Python virtualenv: `~/.virtualenvs/birdnest` (not activated by default in agent shells; call its binaries directly).
- Run the app: `~/.virtualenvs/birdnest/bin/flask --app app run` (uses the committed `birdnest.db`).
- Screenshots and browser tests: the birdnest venv has Playwright (from `requirements-dev.txt`), but its own Chromium build isn't downloaded. Point it at a cached one: `PLAYWRIGHT_CHROMIUM="$HOME/Library/Caches/ms-playwright/chromium-1234/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"`.

- In a Claude Code cloud session there's no virtualenv: `pip install -r requirements.txt` and run `python3 app.py` (PORT env var); Chromium for Playwright is at `/opt/pw-browsers/chromium`.

## Data upkeep

- Weekly, after each show: `python load_playlist.py` (the show, its artists, albums and tracks, a few MusicBrainz retries, and links people added through the to-do lists under the 🤓 in the banner). Then `python load_djs.py add "LINE" --commit` for the show's DJs.
- Building a show without a Spotify playlist: `python add_web.py` (from a shell with the `SPOTIPY_*` variables), then open http://127.0.0.1:5051 (local only; writes `birdnest.db` directly, so not while `load_playlist.py` runs). ＋ New show (date, note, image credit and file, DJs); ＋ between tracks to add one, all from one box: type to search Spotify, or paste a Spotify link (brought in with its artists and album, as the loader does), or paste a YouTube link for a song that isn't on Spotify (the by-hand fields open with title, artist and length filled in, and it offers Spotify matches; "Not on Spotify? Enter it by hand" opens them for anything else; a `YOUTUBE_API_KEY` env var or an untracked `youtube_api_key.txt` adds the length). A show's DJs, note, image credit and image file can be edited any time ("Edit show details"; a DJ name not in the `dj` table asks before being created, and suggests look-alikes; "＋ someone new…" in any picker adds a late arrival). Each track can say who picked it (`playlist_track.dj_id`, optional, prefilled with whoever followed the previous row's picker earlier in the show; the public site doesn't show it yet). Finish show runs what `load_playlist.py` does afterward (`finish.py`, in the background, with a log); "Send to Spotify" makes (or updates) the show's playlist from the page (`export_spotify.py`, needs the redirect URI `http://127.0.0.1:5051/spotify/callback` on the Spotify app; folders aren't in Spotify's API, so move it into Bird Conferences by hand). Update search is just the search index and analysis cache (Finish show does it too). Off-Spotify songs are ordinary tracks with made-up ids starting `off-` (`models.OFF_SPOTIFY`) on the track, its artist and album; they count in every stat, radio leaves them out, and any job that asks Spotify, MusicBrainz or Wikidata about ids must skip them (`spotify_id not like 'off-%'`). Code: `offspotify.py`, `add_web.py`, `finish.py`; tests: `tests/test_offspotify.py`.
- Weekly too, after that: `python refresh_writing.py` (the music writing index, below; no Spotify needed). Don't run it at the same time as `load_playlist.py`: both write `birdnest.db`.
- Every month or two: `python maintenance.py` (the slow Wikidata jobs). Then commit `birdnest.db` and deploy.

## Tests

- `pip install -r requirements-dev.txt`, then `pytest tests` (about 30s). `tests/test_radio.py` covers the sequencer and its endpoints; `tests/test_player.py` drives the radio player in Chromium against a fake Spotify (`tests/fake_spotify.js`: the Web API and Web Playback SDK; `tests/fake_spotify_embed.js`: the Embed iFrame API; both controllable from tests). Browser tests skip without Playwright/Chromium. Change the player's playback function? Add or adjust a test there first. No need to test if it's just layout of the player or tracks components.

## Music writing (Reading)

- An index of music writing from the feeds in `writing_sources.json`, matched to artists and albums: `writing.py` (run `python writing.py help`), `writing_match.py` (matching), `writing_backfill.py` (gentle archive reading), `refresh_writing.py` (the weekly script); `review_web.py` is a local-only page for batch review: `python writing.py review --web`). Crawl state is in `writing_crawl.db`: local, gitignored, never deploy it. What's published goes into `birdnest.db` (tables `writing`, `writing_source`, `writing_match`: titles, dates and links only) and shows at `/reading`, `/reading/<slug>`, Rankings > Publications and "Further reading" on artist and album pages.
- Be gentle with other people's servers: keep the backfill's defaults (2 s between requests per host, small budgets, stop on 429/503, respect robots.txt); a test pins them. No email in the User-Agent.
- Design, rules and open items: `notes/reading.md`. Tests: `tests/test_writing.py`.

## Notes

- Markdown (notes, this file): one line per paragraph or list item, no hard wrapping; the editor wraps to its own width. CLI text (`help`, `sources`) fits the terminal's width.
- `notes/plan.md`: the current plan (what's next, what's done, the weekly and monthly routine).
- `notes/reading.md`: the music writing index: design, matching rules, routine, open items.
- `notes/performance.md`: slow pages, crawlers, the bot block, the `/shows` cache, the Cloudflare rules, what to check.
- `notes/genres.md`: open questions and an experiment idea for genre tagging (backburner).
- `notes/archive/`: finished notes (the design pass, the home page options), kept as history.

## Front end

- Templates in `templates/` extend `_base.html`; shared CSS in `static/style.css`.
- Turbo Drive (vendored in `static/vendor/`) keeps Birds radio playing across pages. Page scripts must be safe to re-run on each page view: no DOMContentLoaded-only init, no top-level `let`/`const` in inline body scripts.
- Birds radio: `radio.py` sequences sets (knows nothing about Spotify); `static/radio-player.js` is the in-page Spotify player and its always-present bar (`data-turbo-permanent`). It keeps Spotify's player iframe alive by overriding Turbo's body render, so don't replace `<body>` wholesale elsewhere.
- The player has two engines (the bar's `data-mode`): `sdk` (Web Playback SDK + Web API) for listeners logged in with Spotify, and `embed` (Spotify's Embed iFrame API, no login, previews unless logged in to Spotify in the browser) for everyone else. The Spotify app is in development mode, which allows only 5 authorized accounts, so `embed` is what the public gets.
