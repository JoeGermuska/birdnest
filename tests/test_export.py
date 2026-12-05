"""Sending a show to Spotify as a playlist (export_spotify.py), against a fake Spotify."""
import base64
import io
import shutil

import pytest

import export_spotify as ex
import offspotify


@pytest.fixture
def con(tmp_path):
    path = tmp_path / 'birdnest.db'
    shutil.copy('birdnest.db', path)
    con = offspotify.connect(str(path))
    yield con
    con.close()


class FakeSp:
    def __init__(self, me='me', owner='me'):
        self.calls, self._me, self._owner = [], me, owner
    def me(self): return {'id': self._me}
    def playlist(self, pid, fields=None): return {'owner': {'id': self._owner}}
    def current_user_playlist_create(self, name, public=True, collaborative=False, description=''):
        self.calls.append(('create', name, public, description))
        return {'id': 'PL1', 'external_urls': {'spotify': 'https://open.spotify.com/playlist/PL1'}}
    def playlist_add_items(self, pid, uris): self.calls.append(('add', pid, list(uris)))
    def playlist_replace_items(self, pid, uris): self.calls.append(('replace', pid, list(uris)))
    def playlist_change_details(self, pid, **kw): self.calls.append(('details', pid, kw))
    def playlist_upload_cover_image(self, pid, b64): self.calls.append(('cover', pid, len(b64)))


def a_show(con):
    return con.execute("select playlist_id from playlist where date = '2021-03-04'").fetchone()[0]


def test_imagine_lines_go_before_the_image_credit():
    text, warnings = ex.description_for('What we played for each other on 3/4/2021. Hi. Playlist image: A bird by B',
                                        [('Song', 'Band', 'Earlier')])
    assert text == ('What we played for each other on 3/4/2021. Hi. You\'ll have to imagine "Song" by Band right after '
                    '"Earlier" cause it ain\'t on Spotify. Playlist image: A bird by B') and not warnings


def test_an_existing_imagine_note_is_left_alone():
    text, _ = ex.description_for('x. You\'ll have to imagine "S" by B.', [('S', 'B', None)])
    assert text == 'x. You\'ll have to imagine "S" by B.'


def test_long_descriptions_drop_imagine_lines_not_the_credit():
    missing = [(f'Song number {i}', 'Some Band', 'Before') for i in range(6)]
    text, warnings = ex.description_for('What we played. Playlist image: A bird by B', missing)
    assert len(text) <= ex.DESCRIPTION_LIMIT and text.endswith('Playlist image: A bird by B') and warnings


def test_html_escaped_descriptions_are_unescaped():
    text, _ = ex.description_for('on 11&#x2F;19&#x2F;2026. You&#x27;ll', [])
    assert text == "on 11/19/2026. You'll"


def test_plan_leaves_out_off_spotify_tracks_and_says_where(con):
    pid = a_show(con)
    n = len(offspotify.show_tracks(con, pid))
    offspotify.insert_track(con, pid, 2, 'Imaginary Song', 'Nobody Known', '', '3:00')
    p = ex.plan(con, pid)
    assert len(p['uris']) == n and all(u.startswith('spotify:track:') and 'off-' not in u for u in p['uris'])
    assert p['missing'][0][0] == 'Imaginary Song' and p['missing'][0][2]  # after the track before it
    assert 'Imaginary Song' in p['description']


def test_send_makes_a_public_playlist_in_order_and_remembers_it(con):
    pid = a_show(con)
    sp = FakeSp()
    con.execute('update playlist set spotify_id = null, spotify_url = null where playlist_id = ?', (pid,))
    r = ex.send(sp, con, pid)
    create = sp.calls[0]
    assert create[0] == 'create' and create[2] is True
    added = [u for c in sp.calls if c[0] == 'add' for u in c[2]]
    assert added == ex.plan(con, pid)['uris'] and all(len(c[2]) <= 100 for c in sp.calls if c[0] == 'add')
    row = con.execute('select spotify_id, spotify_url from playlist where playlist_id = ?', (pid,)).fetchone()
    assert tuple(row) == ('PL1', 'https://open.spotify.com/playlist/PL1') and r['created']


def test_a_show_already_on_spotify_is_not_made_twice(con):
    pid = a_show(con)
    con.execute("update playlist set spotify_id = 'OLD', spotify_url = 'u' where playlist_id = ?", (pid,))
    with pytest.raises(ValueError):
        ex.send(FakeSp(), con, pid)
    sp = FakeSp()
    r = ex.send(sp, con, pid, update=True)
    assert [c[0] for c in sp.calls][:2] == ['replace', 'details'] and not r['created']
    with pytest.raises(ValueError):  # not yours
        ex.send(FakeSp(owner='someone else'), con, pid, update=True)


def test_cover_is_a_square_jpeg_under_the_limit(tmp_path, monkeypatch):
    from PIL import Image
    monkeypatch.setattr(offspotify, 'IMAGES_DIR', str(tmp_path))
    Image.effect_noise((1200, 800), 80).convert('RGB').save(tmp_path / '2030-01-01.png')
    b64 = ex.cover_jpeg_b64('2030-01-01')
    im = Image.open(io.BytesIO(base64.b64decode(b64)))
    assert im.format == 'JPEG' and im.size[0] == im.size[1] and len(b64) <= ex.COVER_BYTES
    assert ex.cover_jpeg_b64('2031-01-01') is None
