"""Tracks that were played but aren't on Spotify, as ordinary tracks of a show.

The show's playlist comes from Spotify (load_playlist.py); a song somebody played from YouTube (or Bandcamp, or an
upload) that Spotify doesn't have is added here, at its place in the show, and from then on counts like any other:
runtime, artists, debuts, repeats, rankings. Internally it is a `track` with a made-up spotify_id starting with
`models.OFF_SPOTIFY` ("off-"), so pages and URLs keep working; the artist (and album, if you give one) get such ids
unless an artist of that name is already in the database, in which case the track joins that artist. The jobs that
ask Spotify, MusicBrainz or Wikidata about ids skip the made-up ones. Radio leaves them out (nothing to play there).

add_web.py is the page for doing this; this module is what it calls.
"""
import hashlib
import json
import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

import models

DB_PATH = 'birdnest.db'
OFF = models.OFF_SPOTIFY
YOUTUBE_ID = re.compile(r'(?:youtu\.be/|youtube\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/)|music\.youtube\.com/watch\?(?:.*&)?v=)([\w-]{11})')


def connect(path=DB_PATH):
    models.add_columns(path)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


def slug(text):
    return models.slugify(text)[:60] or 'x'


def youtube_id(url):
    m = YOUTUBE_ID.search(url or '')
    return m.group(1) if m else None


def clean_url(url):
    """A YouTube link as the plain watch address (no playlist, time or tracking parameters); other links as typed."""
    url = (url or '').strip()
    vid = youtube_id(url)
    return f'https://www.youtube.com/watch?v={vid}' if vid else url


def parse_duration(text):
    """'3:45', '1:02:03' or '225' (seconds) to milliseconds; None if blank. ValueError if it isn't a time."""
    text = (text or '').strip()
    if not text:
        return None
    parts = [int(p) for p in text.split(':')]
    if len(parts) > 3 or any(p < 0 for p in parts):
        raise ValueError(text)
    seconds = 0
    for p in parts:
        seconds = seconds * 60 + p
    return seconds * 1000


def iso_duration_ms(iso):
    """YouTube's PT3M45S."""
    m = re.fullmatch(r'P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', iso or '')
    if not m:
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return (((d * 24 + h) * 60 + mi) * 60 + s) * 1000


def _get_json(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'birdnest-local'})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def split_title(title, channel=''):
    """(title, artist) from a YouTube video's title and channel: "Artist - Title (Official Video)" is the usual shape;
    a channel named "X - Topic" is an auto-generated artist channel and names the artist."""
    title = re.sub(r'\s*[\(\[][^\)\]]*\b(?:official|lyrics?|audio|video|remaster(?:ed)?|hd|hq|4k)\b[^\)\]]*[\)\]]', '', title or '', flags=re.I).strip()
    channel = re.sub(r'\s*-\s*Topic$|VEVO$', '', channel or '').strip()
    for sep in (' - ', ' – ', ' — ', ' | '):
        if sep in title:
            artist, _, song = title.partition(sep)
            return song.strip().strip('"“”'), artist.strip()
    return title, channel


def _key_file(path='youtube_api_key.txt'):
    """The API key kept in a local file (gitignored) instead of the environment."""
    try:
        return open(path).read().strip() or None
    except OSError:
        return None


def lookup(url, api_key=None):
    """What YouTube says about a link: {'title', 'artist', 'duration' (m:ss or ''), 'url', 'source'}. Uses the Data
    API if there's a key (YOUTUBE_API_KEY, or youtube_api_key.txt), which also knows the length; otherwise oEmbed, which doesn't."""
    url = clean_url(url)
    vid = youtube_id(url)
    out = {'url': url, 'title': '', 'artist': '', 'duration': '', 'source': None}
    if not vid:
        return out
    api_key = api_key or os.environ.get('YOUTUBE_API_KEY') or _key_file()
    try:
        if api_key:
            q = urllib.parse.urlencode({'part': 'snippet,contentDetails', 'id': vid, 'key': api_key})
            items = _get_json(f'https://www.googleapis.com/youtube/v3/videos?{q}').get('items') or []
            if items:
                snip, ms = items[0]['snippet'], iso_duration_ms(items[0]['contentDetails'].get('duration'))
                out['title'], out['artist'] = split_title(snip.get('title'), snip.get('channelTitle'))
                out['duration'] = fmt_duration(ms)
                out['source'] = 'youtube-api'
                return out
        j = _get_json('https://www.youtube.com/oembed?' + urllib.parse.urlencode({'url': url, 'format': 'json'}))
        out['title'], out['artist'] = split_title(j.get('title'), j.get('author_name'))
        out['source'] = 'oembed'
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
        pass
    return out


def fmt_duration(ms):
    if not ms:
        return ''
    s = round(ms / 1000)
    return f'{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}' if s >= 3600 else f'{s // 60}:{s % 60:02d}'


def find_artist(con, name):
    """The artist_id of an artist already in the database with this name (ignoring case and spacing), preferring the
    one with a real Spotify page and the most plays; None if there isn't one."""
    key = ' '.join(name.lower().split())
    row = con.execute("""select a.artist_id from artist a
                         left join track_artist ta using(artist_id) left join playlist_track pt using(track_id)
                         where lower(trim(a.name)) = ?
                         group by a.artist_id
                         order by a.spotify_id like 'off-%', count(pt.playlist_id) desc, a.artist_id limit 1""",
                      (key,)).fetchone()
    return row['artist_id'] if row else None


def get_artist(con, name):
    name = ' '.join(name.split())
    found = find_artist(con, name)
    if found:
        return found
    sid = OFF + slug(name)
    row = con.execute("select artist_id from artist where spotify_id = ?", (sid,)).fetchone()
    if row:
        return row['artist_id']
    return con.execute("insert into artist (name, spotify_id, images) values (?, ?, '[]')", (name, sid)).lastrowid


def get_album(con, name, artist_ids):
    name = ' '.join((name or '').split())
    if not name:
        return None
    sid = OFF + slug(name) + '-' + slug(str(artist_ids[0]) if artist_ids else '')
    row = con.execute("select album_id from album where spotify_id = ?", (sid,)).fetchone()
    if row:
        return row['album_id']
    album_id = con.execute("insert into album (spotify_id, name, images) values (?, ?, '[]')", (sid, name)).lastrowid
    for a in artist_ids:
        con.execute("insert into album_artist (album_id, artist_id) values (?, ?)", (album_id, a))
    return album_id


def track_key(title, artists, url):
    """The made-up spotify_id of a track: from the YouTube video if there is one (so the same video played on two
    nights is one track, with repeats counted), otherwise from the title and artists."""
    vid = youtube_id(url)
    if vid:
        return OFF + vid
    return OFF + hashlib.sha1('|'.join([title.lower().strip()] + [a.lower().strip() for a in artists]).encode()).hexdigest()[:12]


def _split_artists(artist):
    return [a.strip() for a in re.split(r'\s*;\s*', artist or '') if a.strip()]


def parse_year(text):
    """A year typed by hand (blank for none) as an int, or ValueError."""
    text = str(text or '').strip()
    if not text:
        return None
    if not text.isdigit() or not 1850 <= int(text) <= date.today().year + 1:
        raise ValueError('the year should be four digits, like 1965')
    return int(text)


def insert_track(con, playlist_id, position, title, artist, url='', duration='', album='', dj_id=None, year=None):
    """Put a track into a show at `position` (0-based; len(tracks) or more means the end), pushing the rest down.
    `artist`: a name, or several separated by semicolons. `duration`: m:ss or blank. Returns the track_id."""
    title = ' '.join((title or '').split())
    artists = _split_artists(artist)
    if not title or not artists:
        raise ValueError('a title and an artist are needed')
    ms = parse_duration(duration)
    year = parse_year(year)
    url = clean_url(url)
    n = con.execute("select count(*) from playlist_track where playlist_id = ?", (playlist_id,)).fetchone()[0]
    position = max(0, min(int(position), n))
    artist_ids = [get_artist(con, a) for a in artists]
    key = track_key(title, artists, url)
    row = con.execute("select track_id from track where spotify_id = ?", (key,)).fetchone()
    if row:
        track_id = row['track_id']
        con.execute("update track set name = ?, duration_ms = coalesce(?, duration_ms), external_url = ?, year = ? where track_id = ?",
                    (title, ms, url or None, year, track_id))
    else:
        track_id = con.execute("insert into track (spotify_id, name, duration_ms, external_url, album_id, year) values (?, ?, ?, ?, ?, ?)",
                               (key, title, ms, url or None, get_album(con, album, artist_ids), year)).lastrowid
        for a in artist_ids:
            con.execute("insert into track_artist (track_id, artist_id) values (?, ?)", (track_id, a))
    _place(con, playlist_id, position, track_id, dj_id)
    return track_id


def _place(con, playlist_id, position, track_id, dj_id=None):
    """Put a track into a show's order at `position`, pushing the rest down."""
    # shift in two steps: the key is (playlist, track, sequence), so a one-step shift could collide with itself
    con.execute("update playlist_track set sequence = sequence + 1000000 where playlist_id = ? and sequence >= ?",
                (playlist_id, position))
    con.execute("update playlist_track set sequence = sequence - 999999 where playlist_id = ? and sequence >= 1000000",
                (playlist_id,))
    con.execute("insert into playlist_track (playlist_id, track_id, sequence, dj_id) values (?, ?, ?, ?)",
                (playlist_id, track_id, position, dj_id or None))


def remove_track(con, playlist_id, sequence):
    """Take an off-Spotify track out of a show (never a Spotify one: that's the playlist's to say), close the gap, and
    delete the track, and an artist or album made up for it, if nothing else uses them."""
    row = con.execute("""select t.track_id, t.spotify_id from playlist_track pt join track t using(track_id)
                         where pt.playlist_id = ? and pt.sequence = ?""", (playlist_id, sequence)).fetchone()
    if not row or not row['spotify_id'].startswith(OFF):
        raise ValueError('not an off-Spotify track')
    track_id = row['track_id']
    con.execute("delete from playlist_track where playlist_id = ? and sequence = ?", (playlist_id, sequence))
    con.execute("update playlist_track set sequence = sequence - 1 where playlist_id = ? and sequence > ?", (playlist_id, sequence))
    if not con.execute("select 1 from playlist_track where track_id = ?", (track_id,)).fetchone():
        album_id = con.execute("select album_id from track where track_id = ?", (track_id,)).fetchone()[0]
        artists = [r[0] for r in con.execute("select artist_id from track_artist where track_id = ?", (track_id,))]
        con.execute("delete from track_artist where track_id = ?", (track_id,))
        con.execute("delete from track where track_id = ?", (track_id,))
        for a in artists:
            if not con.execute("select 1 from track_artist where artist_id = ?", (a,)).fetchone():
                con.execute("delete from album_artist where artist_id = ? and album_id in "
                            "(select album_id from album where spotify_id like 'off-%')", (a,))
                con.execute("delete from artist where artist_id = ? and spotify_id like 'off-%'", (a,))
        if album_id and not con.execute("select 1 from track where album_id = ?", (album_id,)).fetchone():
            con.execute("delete from album where album_id = ? and spotify_id like 'off-%'", (album_id,))


def edit_track(con, playlist_id, sequence, title, artist, url='', duration='', album='', dj_id=None, year=None):
    """Change an off-Spotify track in place: remove it and insert the corrected one at the same place."""
    remove_track(con, playlist_id, sequence)
    return insert_track(con, playlist_id, sequence, title, artist, url, duration, album, dj_id, year)


def set_dj(con, playlist_id, sequence, dj_id):
    """Who picked a track (any track of the show, Spotify's or not); None or 0 for unknown."""
    con.execute("update playlist_track set dj_id = ? where playlist_id = ? and sequence = ?",
                (dj_id or None, playlist_id, sequence))


def show_djs(con, playlist_id):
    return [dict(r) for r in con.execute("select d.dj_id, d.name from show_dj sd join dj d using(dj_id) "
                                         "where sd.playlist_id = ? order by sd.sequence", (playlist_id,))]


def show_tracks(con, playlist_id):
    return [dict(r) for r in con.execute("""
        select pt.sequence, pt.dj_id, t.track_id, t.name, t.duration_ms, t.spotify_id like 'off-%' off, t.external_url, t.year,
               (select group_concat(a.name, '; ') from track_artist ta join artist a using(artist_id) where ta.track_id = t.track_id) artists,
               al.name album
        from playlist_track pt join track t using(track_id) left join album al using(album_id)
        where pt.playlist_id = ? order by pt.sequence""", (playlist_id,))]


def shows(con):
    return [dict(r) for r in con.execute("""
        select p.playlist_id, p.date, p.description, (select count(*) from playlist_track where playlist_id = p.playlist_id) n,
               (select count(*) from playlist_track pt join track t using(track_id)
                where pt.playlist_id = p.playlist_id and t.spotify_id like 'off-%') off
        from playlist p where p.date is not null order by p.date desc""")]


def artist_names(con, query, limit=12):
    q = f'%{query.strip().lower()}%'
    return [r[0] for r in con.execute("""select a.name from artist a left join track_artist ta using(artist_id)
        left join playlist_track pt using(track_id) where lower(a.name) like ?
        group by a.artist_id order by lower(a.name) like ? desc, count(pt.playlist_id) desc limit ?""",
                                      (q, q.rstrip('%').lstrip('%') + '%', limit))]


def rebuild(path=DB_PATH):
    """After changes: the search index and the web app's analysis cache (the app reads both)."""
    session = models.get_session(path, create_all=False)
    models.Database(init_client=False).rebuild_fts(session)
    session.commit()
    session.close()
    import factoids
    factoids.build_cache(path)


# --- Spotify: search, and adding a track that is on it -------------------------------------------------------------

_client = None


def spotify_client():
    """The Spotify client (client credentials from SPOTIPY_CLIENT_ID and SPOTIPY_CLIENT_SECRET), made on first use.
    Tests replace this."""
    global _client
    if _client is None:
        from spotclient import Client
        _client = Client()
    return _client


def spotify_track_id(ref):
    """The id in a Spotify track link (open.spotify.com/track/ID?si=...), URI (spotify:track:ID) or bare id; else None."""
    m = re.search(r'track[/:]([A-Za-z0-9]{22})', ref or '') or re.fullmatch(r'\s*([A-Za-z0-9]{22})\s*', ref or '')
    return m.group(1) if m else None


def _hit(t):
    return {'id': t['id'], 'name': t['name'], 'artists': ', '.join(a['name'] for a in t['artists']),
            'album': (t.get('album') or {}).get('name', ''), 'duration': fmt_duration(t.get('duration_ms')),
            'year': ((t.get('album') or {}).get('release_date') or '')[:4]}


def search_spotify(query, limit=6):
    """Tracks Spotify finds for free text, as [{'id', 'name', 'artists', 'album', 'duration', 'year'}], or for a pasted
    Spotify track link just that track."""
    client = spotify_client()
    tid = spotify_track_id(query)
    if tid:
        return [_hit(t) for t in client.tracks([tid]) if t]
    if not (query or '').strip():
        return []
    return [_hit(t) for t in client._sp.search(q=query.strip(), type='track', limit=limit)['tracks']['items']]


def add_spotify_track(path, playlist_id, position, ref, dj_id=None):
    """Put a track that's on Spotify into a show at `position`: its artists and album come with it, as the playlist
    loader would bring them. Returns the track_id. Raises ValueError for something that isn't a Spotify track."""
    tid = spotify_track_id(ref)
    if not tid:
        raise ValueError("that isn't a Spotify track")
    client = spotify_client()
    found = client.tracks([tid])
    if not found or not found[0]:
        raise ValueError("Spotify doesn't know that track")
    t = found[0]
    t.setdefault('preview_url', None)
    models.add_columns(path)
    db = models.Database(path, init_client=False)
    db.api_client = client
    session = models.get_session(path, create_all=False)
    try:
        track = db.insert_track_from_json(session, t)
        db.fill_in_artists(session, {a['id'] for a in t['artists']})
        session.flush()
        db.fill_in_albums(session)
        session.commit()
        track_id = track.track_id
    finally:
        session.close()
    con = connect(path)
    try:
        n = con.execute("select count(*) from playlist_track where playlist_id = ?", (playlist_id,)).fetchone()[0]
        _place(con, playlist_id, max(0, min(int(position), n)), track_id, dj_id)
        con.commit()
    finally:
        con.close()
    return track_id


# --- a show of our own, with no Spotify playlist behind it ------------------------------------------------------

def create_show(con, show_date, note='', image_credit='', djs='', name=''):
    """A new, empty show for a date (YYYY-MM-DD), described the way the Spotify playlists' descriptions were
    ("What we played for each other on 12/3/2026. <note> Playlist image: <credit>"), which the show page reads.
    Returns its playlist_id. ValueError if the date is bad or there is already a show that day."""
    from datetime import date as _date
    try:
        d = _date.fromisoformat(show_date)
    except (TypeError, ValueError):
        raise ValueError('a date like 2026-12-03 is needed')
    if con.execute("select 1 from playlist where date = ?", (d.isoformat(),)).fetchone():
        raise ValueError(f'there is already a show on {d}')
    text = f"What we played for each other on {d.month}/{d.day}/{d.year}."
    if note.strip():
        text += ' ' + ' '.join(note.split())
    if image_credit.strip():
        text += ' Playlist image: ' + ' '.join(image_credit.split())
    return con.execute("insert into playlist (name, description, date) values (?, ?, ?)",
                       (name.strip() or f"Conference of the Birds {d.isoformat()}", text, d.isoformat())).lastrowid


IMAGES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'images')


def save_image(show_date, filename, data):
    """A show's picture: static/images/<date>.<ext>, which the site looks for before anything else."""
    ext = os.path.splitext(filename or '')[1].lower()
    if ext not in ('.jpg', '.jpeg', '.png', '.webp'):
        raise ValueError('the image should be a .jpg, .png or .webp')
    for old in ('.jpg', '.jpeg', '.png', '.webp'):
        try:
            os.remove(os.path.join(IMAGES_DIR, show_date + old))
        except OSError:
            pass
    with open(os.path.join(IMAGES_DIR, show_date + ext), 'wb') as out:
        out.write(data)


# --- a show's details, editable any time ------------------------------------------------------------------------

class NewDJs(ValueError):
    """Names that aren't DJs yet: the caller should confirm before creating them."""
    def __init__(self, names, suggestions):
        super().__init__('new DJs: ' + ', '.join(names))
        self.names, self.suggestions = names, suggestions


def parse_dj_names(text):
    """'Heath, Joe' to ['Heath', 'Joe'], in order, no repeats (ignoring case)."""
    out, seen = [], set()
    for n in re.split(r'[,;]', text or ''):
        n = ' '.join(n.split())
        if n and n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return out


def check_djs(con, names):
    """[{'name' (as spelled in the database when known), 'dj_id' or None, 'similar': [names]}] for what was typed."""
    import difflib
    known = {r['name'].lower(): (r['dj_id'], r['name']) for r in con.execute("select dj_id, name from dj")}
    out = []
    for n in names:
        if n.lower() in known:
            out.append({'name': known[n.lower()][1], 'dj_id': known[n.lower()][0], 'similar': []})
        else:
            near = difflib.get_close_matches(n.lower(), list(known), n=3, cutoff=0.6)
            near += [k for k in known if k.startswith(n.lower()) and k not in near]
            out.append({'name': n, 'dj_id': None, 'similar': [known[k][1] for k in near][:4]})
    return out


def set_show_djs(con, playlist_id, names, create=False):
    """Make `names` (in order) the show's DJs, keeping notes like "first time!" for those who stay. A name that isn't a
    DJ yet raises NewDJs unless create=True. A DJ left with no shows at all is dropped (as load_djs does)."""
    checked = check_djs(con, names)
    new = [c for c in checked if c['dj_id'] is None]
    if new and not create:
        raise NewDJs([c['name'] for c in new], {c['name']: c['similar'] for c in new})
    notes = {r['dj_id']: r['note'] for r in con.execute("select dj_id, note from show_dj where playlist_id = ?", (playlist_id,))}
    con.execute("delete from show_dj where playlist_id = ?", (playlist_id,))
    for seq, c in enumerate(checked):
        dj_id = c['dj_id']
        if dj_id is None:
            base = slug(c['name'])
            slugs = {r[0] for r in con.execute("select slug from dj")}
            unique = base if base not in slugs else next(f'{base}-{i}' for i in range(2, 99) if f'{base}-{i}' not in slugs)
            dj_id = con.execute("insert into dj (name, slug) values (?, ?)", (c['name'], unique)).lastrowid
        con.execute("insert into show_dj (playlist_id, dj_id, sequence, note) values (?, ?, ?, ?)",
                    (playlist_id, dj_id, seq, notes.get(dj_id)))
    con.execute("update playlist_track set dj_id = null where playlist_id = ? and dj_id not in "
                "(select dj_id from show_dj where playlist_id = ?)", (playlist_id, playlist_id))
    con.execute("delete from dj where dj_id not in (select dj_id from show_dj)")


def add_show_dj(con, playlist_id, name, create=False):
    """Someone joined: append them to the show's DJs (NewDJs if they aren't a DJ yet and create is False)."""
    names = [d['name'] for d in show_djs(con, playlist_id)]
    found = check_djs(con, [name])[0]
    if found['name'].lower() not in {n.lower() for n in names}:
        names.append(found['name'])
    set_show_djs(con, playlist_id, names, create)
    return check_djs(con, [name])[0]['dj_id']


PLAYED_ON = re.compile(r'^\s*What [^.]{1,60}? played for each other on [\d/]+\.?\s*')


def image_path(date):
    """The show's picture file, or None."""
    return next((p for e in ('jpg', 'jpeg', 'png', 'webp') if os.path.exists(p := os.path.join(IMAGES_DIR, f'{date}.{e}'))), None)


def show_meta(con, playlist_id):
    """{'date', 'note', 'credit', 'has_image', 'spotify_url'} from a show's description, split the way the show page does."""
    import html as _html
    row = con.execute("select date, description, spotify_url from playlist where playlist_id = ?", (playlist_id,)).fetchone()
    text = PLAYED_ON.sub('', _html.unescape(row['description'] or ''))
    note, _, credit = text.partition('Playlist image:')
    image = next((e for e in ('jpg', 'jpeg', 'png', 'webp') if os.path.exists(os.path.join(IMAGES_DIR, f"{row['date']}.{e}"))), None)
    return {'date': row['date'], 'note': ' '.join(note.split()), 'credit': ' '.join(credit.split()).rstrip('.') if credit else '',
            'has_image': bool(image), 'spotify_url': row['spotify_url']}


def update_show(con, playlist_id, note, credit):
    """Rewrite a show's note and image credit in its description, keeping the "What we played for each other on <date>."
    opening it already had (or making one)."""
    import html as _html
    from datetime import date as _date
    row = con.execute("select date, description from playlist where playlist_id = ?", (playlist_id,)).fetchone()
    old = _html.unescape(row['description'] or '')
    opening = PLAYED_ON.match(old)
    d = _date.fromisoformat(row['date'])
    text = (opening.group(0).strip() if opening else f"What we played for each other on {d.month}/{d.day}/{d.year}.")
    if note.strip():
        text += ' ' + ' '.join(note.split())
    if credit.strip():
        text += ' Playlist image: ' + ' '.join(credit.split())
    con.execute("update playlist set description = ? where playlist_id = ?", (text, playlist_id))
