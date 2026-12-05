# Plan

Current as of 2026-12-03. Earlier versions of this file were a design pass plus "ways in" work; both are done, and their notes are in `notes/archive/`. The music-writing index has its own document, `notes/reading.md`. Genres: `notes/genres.md` (backburner).

## Next, roughly in order

1. **Reading, day to day** (`notes/reading.md`): work down the review queue (`python writing.py review`, 440 waiting), let the weekly `refresh_writing.py` drain the backfill (~36,000 candidate pages, slowly on purpose), watch `python writing.py sources` for sources that never yield.
2. **Reading, small features** (each an evening): "writing about what we played" on show pages; a latest-reading strip on the home page; a ✎ marker on the artists ranking.
3. **Labels, the rest** (below): compilation and reissue share per show; imprint grouping; indie vs. major share over time; DJ label fingerprints; Chicago labels.
4. **More linking to-do lists** (below): artists MusicBrainz doesn't know; labels.
5. **Genres**: the per-play genre experiment, and the audio-features idea (`notes/genres.md`).
6. **Radio**: "Play on Spotify" (Spotify Connect) and Apple Music, if wanted. Playing the off-Spotify songs (a YouTube embed engine, a third kind of player) is very low priority.
7. **Building shows without a Spotify playlist** (built 2026-12-03; next steps in the section below).

## Shows built on `add_web.py` (built 2026-12-03)

Shows played on a YouTube-based service have songs Spotify lacks. `add_web.py` (local page; `offspotify.py`, `finish.py`; see CLAUDE.md) makes a show, adds tracks from Spotify or by hand, records who picked each one, and runs the post-load jobs. Off-Spotify songs are ordinary tracks with made-up `off-` ids and count like any other. The work is on the branch `off-spotify-tracks`. Next, roughly in this order:

1. **Merge to `main` and deploy**, before the next show; then make `add_web.py` the weekly routine in CLAUDE.md and drop `load_playlist.py` from it (keep the file for the old flow).
2. **Export a show to a Spotify playlist** (built 2026-12-05, `export_spotify.py`, "Send to Spotify" on the page): a public playlist of the show's Spotify tracks in order, the show's name, description (plus, when some tracks aren't on Spotify, "Includes tracks not on Spotify: see birdsconferring.com/playlist/<date> for the complete playlist"; a long note is cut to keep it within Spotify's 300 characters) and cover; the id and link are saved on the show, and sending again offers to replace that playlist's tracks. Needs `http://127.0.0.1:5051/spotify/callback` in the Spotify app's redirect URIs; the token is `.cache-export`. Not done: Spotify's API cannot put playlists in folders, so drag each into Bird Conferences by hand. Open: the playlist name has no `JQBX ::` prefix (the older ones do).
3. **Per-track pickers on the site** (show page built 2026-12-05): a "Picked by" column on a show's page, only when some track has a pick, linking to the DJ's page (on phones the name sits under the time); the "In the room" tooltip says so. Deferred until more picks accumulate (only the 2026-12-03 show has them so far): per-DJ pages (what they brought, who follows whom), and whether the home page or search should say it.
4. **"Found it on Spotify" swap** (tabled 2026-12-05): not needed unless the slip keeps happening (passing on a Spotify match for what is the same recording as the YouTube video). If it does: a row action that replaces the hand-added track with the Spotify one, keeping its place and picker; deleting the row and adding it again from Spotify does the same today, minus the re-picked DJ. Songs that stay off Spotify are mostly special versions (live performances and the like) and should stay as played. An optional Spotify alternate on such a track, used only by radio and the Spotify export, was considered and left out; open question if it comes back: does a live version stand in for the studio one in play counts?
5. **Merge duplicate artists** (tabled 2026-12-05): the case planned for (an artist first added by hand, later arriving from Spotify) hasn't happened: of 5 hand-added artists none has a Spotify twin yet, and adding by hand already prefers an existing artist. Separately, 21 names appear twice in the database as two Spotify ids (Kae Tempest, Booker T. Jones, Lou Donaldson, Crystal Waters, Isaiah Collier...); some are one person under two ids, some are different people (Air, Joe Talbot), so merging needs a person's call on each pair. If it's wanted: a review tool in `add_web.py` listing same-name pairs (same / different), merging plays, albums and stats under one artist page; also covers a hand-added artist's twin.
6. **Years and labels for off-Spotify songs** (year built 2026-12-05): no automatic lookups, since MusicBrainz matches by artist and title would find nothing for live, TV and radio versions, or match the studio release and give a special performance the studio year. Instead an optional hand-entered "Year" (of the performance or recording) on the add and edit form, stored in `track.year` and used for Era and song age when a song has no release data of its own; set so far for the 2026-12-03 RHCP (1989), Donna Loren (1965), Madonna (1984) and Steel Pulse (1979) clips and Jamose (1989, per Discogs). Labels stay out (a broadcast has none). Idea, not built: an optional reference link on a track (MusicBrainz, Discogs...), shown on the show page, and later year or label pulled from a MusicBrainz id by the weekly job.
7. **A visible mark** (built 2026-12-05): the show header says "N not on Spotify" (tooltip explains they count like any other track), and the red play icon that plays a hand-added song now also appears on artist pages and search results, not only on the show page. Left out: a mark on the radio and ranking lists, which skip these songs or don't show icons.
8. **The old "imagine" shows** (mostly done 2026-12-05): 13 shows named 16 songs only in their notes. Added at their places with the note's "imagine" sentence cut, no picker: 2026-11-19, 2026-10-15, 2026-10-01, 2026-09-17 (with links Joe found) and, as plain entries with no link or length because search found nothing, 2026-06-11 Ghetto Love, 2025-08-28 The Rhythmologist (the note said "Rhythologist"; NTS lists it as Jamose, Wild Pitch 1994), 2025-07-24 42nd Street, 2025-04-24 two mscz tracks, 2024-09-19 45 and Rising (Cut Copy Remix), 2024-05-09 See (Kleptones): links since added for Ghetto Love, The Rhythmologist, the two mscz tracks (Bandcamp, no length: its page blocks fetching) and See; still without one: 42nd Street and 45 and Rising (paste with the page's "edit"). Wishful, because the notes give no position (and Deepcut's history only reaches back one show): 2025-11-20 Flirty and Cats; 2025-08-28 How Ya Want It (PZ Punchup Remix), whose note still says to imagine it; 2025-05-01 A Modo Tuo (a different version, no artist); 2024-12-19 I Touched It by L'Trimm (the note says after "Eenie Meenie Beats", which is not in that show's list). Those notes keep their sentences.

Not doing: editing a show's date (nothing to check a date against; the earlier analysis pass cleaned what could be).

## Done: the site (September-October 2026)

- [X]  Groundwork: home tiles are real links; `<!DOCTYPE>`/charset/viewport in `_base.html`; banner wraps on phones; player bar fits phones and the page reserves its height; pages no longer widen past a phone screen.
- [X]  Home page: tile wall as a grid, the latest show big, "this week in past years", note cards mixed in; lightened 2026-10-04 (latest show, this week in past years, 10 random shows with two note cards). "This week" is laid out for 6 past years; revisit after the next anniversary.
- [X]  Banner: a paper masthead (`_nav.html`), two rows on phones; type is Alegreya Sans for titles, labels and controls and David Libre for reading, as `--font-display`/`--font-body` and color tokens on `:root` in `style.css`.
- [X]  Design pass on the other pages: tokens for colors, fonts and small sizes; dark mode redefines the color tokens (follows the system; the banner's switch picks the other); links are ink; track tables become cards on phones.
- [X]  Browse page `/shows`: "In the room" is additive (DJ chips; several means the shows they were all in), "Heavy on" genre chips, a Sort by menu (songs, length, median release year, new artists, repeats, room), shuffle with no seed in the link (crawlers once found an endless supply of seeded URLs; robots.txt blocks Amazonbot and GPTBot outright).
- [X]  Cover captions for older shows: `load_captions.py` loads the Google Doc's "Birds" section (5/2020 to 10/2024) into `cover_caption`; 269 of 284 shows had one. Missing: 2020-04-07, 04-16, 04-23, 2020-12-10, 2024-11-21, 2025-01-02, 01-30, 02-27, 03-13, 10-01, 10-30, 2026-01-08, 04-02, 04-16, 06-11. Rerun from a Markdown download of the doc to fix a caption or get the emoji back (one in 12/23/2021 was lost).
- [X]  The show page's "usual mix" row is words ("heavy on soul, funk & blues", "a typical mix for its time", `mix_summary`, `SHOW_LEAN`); DJ pages dropped their mix and song age comparisons (nothing says who picked what).
- [X]  `/heath` (show sizes, song lengths, back-to-backs, six-minute radio), linked from Heath's DJ page only.
- [X]  Speed: tile-size cover images, inline SVG icons, long caching of versioned static files, robots.txt off the endless radio/search URLs, gunicorn `--max-requests` and access logs. The Fly machine was OOM-killed again on 2026-10-08 under crawler load and is now **512 MB** (`fly scale memory 512`).

## Birds radio player

- [X]  Like (♥ saves to Liked Songs); add to my queue playlist (＋; chosen in the Tracks drawer, remembered in the browser); genre radio, show and artist radio lean toward that circle; idle ▶ starts a random set; the player drives each track itself (2001df9). Two engines: `sdk` (Web Playback SDK, logged-in listeners) and `embed` (Embed iFrame API, everyone else; Spotify's development mode allows only 5 authorized accounts).
- Later: **Play on Spotify** (remote-control mode, a "Play on…" device picker via Spotify Connect). Works where the in-browser player can't (iPhone Safari), real background audio and lock-screen controls. But the page still has to be open to feed the next tracks (poll /me/player every few seconds, queue one or two ahead); Spotify's queue can't be edited; a server-side feeder would survive closed tabs but needs per-user token storage the deployment doesn't have. Since 2001df9 the player no longer queues ahead, so switching playback to the Spotify app stops the radio after that track.
- Later: Apple Music in the player (ISRC-based: a `track_provider` table, a MusicKit JS adapter).

## Albums, labels, artist pages

Spotify's `label` mostly names today's catalog owner, not the label a record came out on (2,965 label strings, 1,893 used once), so label rankings come from MusicBrainz instead.

- [X]  Album details from Spotify (`refresh_albums.py`): release date, type, track count, UPC, ℗/© lines.
- [X]  First release dates from MusicBrainz by ISRC (`enrich_mb_recordings.py`, `mb_recording`); `factoids.best_release` picks each track's earliest date. 46% of plays got their year from MusicBrainz at the 2026-10-02 backfill.
- [X]  Song age: Rankings > Song age, an Era row on show pages, Oldest song / Hot off the press facts.
- [X]  Album pages and rankings (`/album/<spotify id>`, Rankings > Albums, album radio); duplicate Spotify copies and editions in one release group count as one album. Outside links from `enrich_mb_albums.py`.
- [X]  **Labels from MusicBrainz**: UPC to release to label (1,824 labels, original label for 3,776 albums), label pages (`/label/<mbid>`, label radio), Rankings > Labels. Still open: group label strings under parents/imprints; indie vs. major share over time; DJ label fingerprints; Chicago labels.
- [ ]  Compilation and reissue share per show.
- [X]  Artist pages: Wikidata's short description, home area with a flag and years (MusicBrainz), social links.
- [X]  To-do lists under the 🤓 (Wikidata artists, Wikidata albums, MusicBrainz albums); bulk mode.

## Linking to-do lists: ways to grow them

Slow and steady is fine (`TODO_PAGES` in `app.py`, one shared template; each new list needs a candidate table built at load time plus a live check from the browser). The weekly load picks up what people fix (`enrich_wikidata.main(no_data=True)`; `enrich_mb_albums.py` re-checks barcode matches for a Spotify link). The slow jobs (artist candidates for /todo/wikidata, refreshing every artist's links and descriptions) are in `maintenance.py`, every month or two. **Idea, not built:** make the candidate search incremental, so artists who appear after a show don't wait for the monthly run to show up on /todo/wikidata (search only artists not searched before; `--all` keeps the full rebuild).

- Artists whose Wikidata item we reached through MusicBrainz but which has no Spotify artist ID (P1902): near-certain.
- Artists MusicBrainz doesn't know at all (no Spotify link on any MusicBrainz artist).
- Labels: Wikidata items without a MusicBrainz label ID (P966), and labels with no Wikidata item.
- QuickStatements export of reviewed rows (once the account is autoconfirmed).

## /heath, ideas for more

Song length by release decade (the MusicBrainz dates are in now); per-DJ pace; back-to-backs by the same album or label.

## Reading, in one paragraph

An index of music writing from ~43 hand-picked feeds, matched to artists and albums, published as titles, dates and links (`/reading`, a page per publication, Rankings > Publications, Further reading on artist and album pages). Local crawl state in `writing_crawl.db`, matches published into `birdnest.db`. Full design, matching rules, routine and open items: `notes/reading.md`.

## Operations

| when | what | notes |
|---|---|---|
| weekly, after each show | `python load_playlist.py`, then `python load_djs.py add "LINE" --commit`, then `python refresh_writing.py` | the last needs no Spotify credentials; don't run them at the same time (both write `birdnest.db`) |
| every month or two | `python maintenance.py` | the slow Wikidata jobs |
| after any of the above | commit `birdnest.db`, `fly deploy --ha=false` | |
| occasionally | `python drift_check.py` | read-only canary for Spotify API restrictions |

- Fly apps: `birdsconferring` (the site, one 512 MB machine, volume-less; the database ships in the image). The Bluesky sampler (`birds-music-sampler`) was scaled to zero on 2026-10-18; see `~/src/music-sampler/README.md`.
- Running unattended (a scheduled job on the laptop, or in the cloud) was considered and parked: the DJ line and a look at the diff before deploying are a few minutes of weekly judgment worth keeping.
- Known weak spot: `artist_link` has at least one wrong row (Juana Molina's Bandcamp points at `daily.bandcamp.com`).

## Loose ends

- Spotify: the app is in development mode (add each friend to its user list).
- In dark mode using search, the highlight for the suggestion may still be too hard to see (not rechecked).
- `README.md` is the original scratch list of links and technologies; it could use a rewrite or a delete.
- [X]  Search suggestions: `/autocomplete` returns `{type, label, detail, url}` for artists, albums and genres (exact match first, then name starts with it, then a word does, then anywhere; ties by shows) and a click goes straight to the page; plain Enter still runs the text search; `rebuild_fts` no longer repeats artists. Not rechecked: how it reads in dark mode and on a phone. The analysis behind it (the first guess, that "Peter Gabriel; Peter Gabriel" was an artist/album pair, was wrong):
  - That string is the same artist twice. `rebuild_fts` (`models.py`) joins `playlist` and `playlist_track`, so a track played in two shows gets two rows per artist before `GROUP_CONCAT` and the artist repeats ("Jack Jacobs;Jack Jacobs", "Musical Youth;Musical Youth;Musical Youth"). It also means the index has one row per track, with all its artists in a single `artist` string joined by `;` (1,832 of 8,434 rows have more than one). Fix: collapse repeats (`DISTINCT` in a subquery, or drop the playlist join and filter with `exists`).
  - So a suggestion for a multi-artist track is the whole `A;B;C` string, which names no single page. Suggestions should be per artist, not per track.
  - Separately, `get_autocomplete_suggestions` returns bare strings, deduplicated by text, so an artist and an album with the same name collapse into one entry (275 names are both an artist and an album, e.g. "Peter Gabriel" has several self-titled albums), and equal album names are different albums ("Greatest Hits" 13 times, "II" 4). Those do need a label or one entry per page.
  - Shape to aim for: `/autocomplete` returns `{type, label, url}` objects built from the same `history` the search page uses (artists with shows, albums with `spotify_id`, genres), with a "· album by X" style label where names clash; `_nav.html` navigates to `url` on click or Enter, and a plain Enter with no highlighted suggestion still runs the text search. Track titles stay a text search.
  - Decided: a track-title suggestion just runs the text search.
  - Still to check: how prefix matching ranks against a name-prefix match on artists, and what to do about the cold start of `history`. Cost per keystroke is not a worry: scanning all 6,746 artists takes about 2.5 ms once `history` is loaded (the first load takes about 5 s, as it already does for `/search`).
