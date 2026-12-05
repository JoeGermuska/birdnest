"""Sending a show to Spotify as a playlist of your own, from the local page (add_web.py).

What goes up: the show's tracks that are on Spotify, in order; the name and description the show has here (plus a
"you'll have to imagine ..." line for each track that isn't on Spotify, the way the older shows' notes said it);
the show's picture as the cover. The playlist is public, like the earlier ones.

Spotify's Web API can't put a playlist in a folder, so the new playlist lands at the top of your library: drag it into
Bird Conferences yourself.

Logging in: the first time, the page sends you to Spotify and back (the redirect URI
http://127.0.0.1:5051/spotify/callback must be listed in the Spotify app's settings, with the port you run the page
on). The token is kept in `.cache-export` (gitignored).
"""
import base64
import html
import io
import os

import offspotify

SCOPES = 'playlist-modify-public playlist-modify-private ugc-image-upload'
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.cache-export')
DESCRIPTION_LIMIT = 300  # Spotify cuts playlist descriptions here
COVER_BYTES = 256 * 1024  # the most Spotify takes, as base64


def auth_manager(port):
    from spotipy.oauth2 import SpotifyOAuth
    return SpotifyOAuth(scope=SCOPES, redirect_uri=f'http://127.0.0.1:{port}/spotify/callback', cache_path=CACHE,
                        open_browser=False)


def user_client(port):
    """A Spotify client logged in as you, or None if you haven't logged in (or the scopes changed)."""
    import spotipy
    auth = auth_manager(port)
    token = auth.validate_token(auth.cache_handler.get_cached_token())
    return spotipy.Spotify(auth_manager=auth) if token else None


def imagine_line(title, artists, after):
    line = f'You\'ll have to imagine "{title}" by {artists}'
    return line + (f' right after "{after}"' if after else '') + " cause it ain't on Spotify."


def description_for(show_description, missing):
    """(text, warnings): the show's description with an imagine line for each missing track, put before the image
    credit, and cut to what Spotify allows (dropping imagine lines from the end first)."""
    text = ' '.join(html.unescape(show_description or '').split())
    before, sep, credit = text.partition('Playlist image:')
    before = before.strip()
    lines = [imagine_line(*m) for m in missing if 'imagine' not in text.lower()]
    tail = (' ' + sep + credit.rstrip()) if sep else ''
    kept = list(lines)
    while kept and len(' '.join([before] + kept).strip() + tail) > DESCRIPTION_LIMIT:
        kept.pop()
    out = ' '.join([before] + kept).strip() + tail
    warnings = []
    if len(kept) < len(lines):
        warnings.append(f"the description is too long for Spotify's {DESCRIPTION_LIMIT} characters, so "
                        f"{len(lines) - len(kept)} \"imagine\" line(s) were left out")
    if len(out) > DESCRIPTION_LIMIT:
        out = out[:DESCRIPTION_LIMIT - 1].rstrip() + '…'
        warnings.append(f"the description was cut to Spotify's {DESCRIPTION_LIMIT} characters")
    return out, warnings


def plan(con, playlist_id):
    """What sending the show would do: {'name', 'description', 'uris', 'missing', 'warnings', 'spotify_id', 'spotify_url'}."""
    row = con.execute('select name, description, spotify_id, spotify_url, date from playlist where playlist_id = ?',
                      (playlist_id,)).fetchone()
    uris, missing, previous = [], [], None
    for t in offspotify.show_tracks(con, playlist_id):
        if t['off']:
            missing.append((t['name'], (t['artists'] or '').replace('; ', ' & '), previous))
            continue
        sid = con.execute('select spotify_id from track where track_id = ?', (t['track_id'],)).fetchone()[0]
        uris.append('spotify:track:' + sid)
        previous = t['name']
    description, warnings = description_for(row['description'], missing)
    return {'name': row['name'], 'date': row['date'], 'description': description, 'uris': uris, 'missing': missing,
            'warnings': warnings, 'spotify_id': row['spotify_id'], 'spotify_url': row['spotify_url']}


def cover_jpeg_b64(date):
    """The show's picture as the base64 JPEG Spotify wants as a cover (square, under 256 KB), or None if there isn't one."""
    path = next((os.path.join(offspotify.IMAGES_DIR, f'{date}.{e}') for e in ('jpg', 'jpeg', 'png', 'webp')
                 if os.path.exists(os.path.join(offspotify.IMAGES_DIR, f'{date}.{e}'))), None)
    if not path:
        return None
    from PIL import Image
    im = Image.open(path).convert('RGB')
    side = min(im.size)
    left, top = (im.width - side) // 2, (im.height - side) // 2
    im = im.crop((left, top, left + side, top + side)).resize((min(side, 640),) * 2)
    for quality in (90, 80, 70, 60, 50, 40):
        buf = io.BytesIO()
        im.save(buf, 'JPEG', quality=quality)
        data = base64.b64encode(buf.getvalue())
        if len(data) <= COVER_BYTES:
            return data.decode()
    return None


def send(sp, con, playlist_id, update=False):
    """Create the show's playlist on Spotify (or, with update=True and a playlist of yours already linked, replace its
    tracks, description and cover) and save its id and link on the show. Returns {'url', 'count', 'created', 'warnings'}."""
    p = plan(con, playlist_id)
    if not p['uris']:
        raise ValueError('none of this show\'s tracks are on Spotify')
    warnings = list(p['warnings'])
    if p['spotify_id'] and not update:
        raise ValueError('this show is already on Spotify; update it instead')
    if p['spotify_id']:
        if sp.playlist(p['spotify_id'], fields='owner.id')['owner']['id'] != sp.me()['id']:
            raise ValueError("that playlist isn't yours, so it can't be updated")
        sid, url = p['spotify_id'], p['spotify_url']
        sp.playlist_replace_items(sid, p['uris'][:100])
        sp.playlist_change_details(sid, description=p['description'])
    else:
        made = sp.current_user_playlist_create(p['name'], public=True, description=p['description'])
        sid, url = made['id'], made['external_urls']['spotify']
        sp.playlist_add_items(sid, p['uris'][:100])
        # saved at once: if something below fails, the next try updates this playlist rather than making another
        con.execute('update playlist set spotify_id = ?, spotify_url = ? where playlist_id = ?', (sid, url, playlist_id))
        con.commit()
    for i in range(100, len(p['uris']), 100):
        sp.playlist_add_items(sid, p['uris'][i:i + 100])
    try:
        cover = cover_jpeg_b64(p['date'])
        if cover:
            sp.playlist_upload_cover_image(sid, cover)
        else:
            warnings.append('no cover image sent (there is no picture for this show, or it would not fit)')
    except Exception as e:  # the playlist is made; the cover is a nicety
        warnings.append(f'the cover image was not sent: {e}')
    con.execute('update playlist set spotify_id = ?, spotify_url = ? where playlist_id = ?', (sid, url, playlist_id))
    con.commit()
    return {'url': url, 'count': len(p['uris']), 'created': not update, 'warnings': warnings}
