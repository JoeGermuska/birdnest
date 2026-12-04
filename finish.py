"""What load_playlist.py does after loading a show, for a show built on add_web.py: snapshot the night's artists,
fill in albums, look things up on MusicBrainz and Wikidata, make the image tile, rebuild the search index and the
analysis cache. Slow (MusicBrainz is polite-rate-limited), so add_web.py runs it in the background and shows the log.

    python finish.py 2026-12-03        # or run it by hand for a show's date

Each step is tried on its own; one failing (Spotify or MusicBrainz down) doesn't stop the rest, and rerunning is safe."""
import sqlite3
import sys

import offspotify


def finish(path, playlist_id, log=print):
    con = sqlite3.connect(path)
    rows = con.execute("select pt.track_id, t.album_id, ta.artist_id from playlist_track pt join track t using(track_id) "
                       "left join track_artist ta using(track_id) where pt.playlist_id = ?", (playlist_id,)).fetchall()
    con.close()
    track_ids = sorted({r[0] for r in rows})
    album_ids = sorted({r[1] for r in rows if r[1]})
    artist_ids = {r[2] for r in rows if r[2]}

    def step(label, fn):
        log(f"{label} …")
        try:
            fn()
            log(f"{label}: done")
        except Exception as e:  # keep going; say what happened
            log(f"{label}: FAILED, {type(e).__name__}: {e}")

    import refresh_artists, refresh_albums, enrich_musicbrainz, enrich_mb_recordings, enrich_mb_albums
    import enrich_wikidata, wikidata_album_todo, make_tiles
    step("artists: snapshot tonight's, refresh any due", lambda: refresh_artists.main(path, force_ids=artist_ids))
    step("albums: details from Spotify", lambda: refresh_albums.main(path))
    step("artists: look up new ones on MusicBrainz", lambda: enrich_musicbrainz.main(path))
    step("tracks: first release dates (MusicBrainz)", lambda: enrich_mb_recordings.main(path, track_ids=track_ids, retries=100))
    step("albums: MusicBrainz links", lambda: enrich_mb_albums.main(path, album_ids=album_ids, retries=50))
    step("artists: Wikidata links", lambda: enrich_wikidata.main(path, no_data=True))
    step("artists: short descriptions", lambda: enrich_wikidata.describe(path))
    step("albums: Wikidata to-do list", lambda: wikidata_album_todo.main(path))
    step("image: tile", make_tiles.main)
    step("search index and analysis cache", lambda: offspotify.rebuild(path))
    log("all done")


if __name__ == '__main__':
    path = 'birdnest.db'
    con = sqlite3.connect(path)
    row = con.execute("select playlist_id from playlist where date = ?", (sys.argv[1] if len(sys.argv) > 1 else '',)).fetchone()
    con.close()
    if not row:
        sys.exit('usage: python finish.py YYYY-MM-DD   (a show already in the database)')
    finish(path, row[0])
