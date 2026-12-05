"""Tracks that aren't on Spotify, added to a show by add_web.py (offspotify.py): they sit in the show's order and count
like any other track, and nothing treats their made-up ids as Spotify's."""
import shutil
import sqlite3

import pytest

import factoids
import offspotify


@pytest.fixture
def con(tmp_path):
    path = tmp_path / 'birdnest.db'
    shutil.copy('birdnest.db', path)
    con = offspotify.connect(str(path))
    con.execute('pragma user_version')  # opened
    yield con
    con.close()


def path_of(con):
    return con.execute('pragma database_list').fetchone()[2]


def a_show(con):
    return con.execute("select playlist_id from playlist where date = '2021-03-04'").fetchone()[0]


def test_insert_goes_where_asked_and_the_rest_move_down(con):
    pid = a_show(con)
    before = offspotify.show_tracks(con, pid)
    offspotify.insert_track(con, pid, 3, 'Imaginary Song', 'Nobody Known', 'https://youtu.be/abcdefghijk?t=9', '3:12')
    after = offspotify.show_tracks(con, pid)
    assert [t['name'] for t in after] == [t['name'] for t in before[:3]] + ['Imaginary Song'] + [t['name'] for t in before[3:]]
    assert [t['sequence'] for t in after] == list(range(len(before) + 1))
    new = after[3]
    assert new['off'] and new['external_url'] == 'https://www.youtube.com/watch?v=abcdefghijk' and new['duration_ms'] == 192000


def test_it_counts_like_any_other_track(con):
    pid = a_show(con)
    n = len(offspotify.show_tracks(con, pid))
    offspotify.insert_track(con, pid, 0, 'Imaginary Song', 'Nobody Known', '', '3:00')
    con.commit()
    h = factoids.History(path_of(con))
    assert h.show_stats(pid)['tracks'] == n + 1
    row = h.show_rows(pid)[0]
    assert row['name'] == 'Imaginary Song' and row['spotify_url'] is None
    assert row['notes'].debut_artists == ['Nobody Known']
    assert row['artists'][0]['spotify_id'].startswith('off-')


def test_a_known_artist_gets_the_track_not_a_second_page(con):
    pid = a_show(con)
    known = con.execute("select name, artist_id from artist where spotify_id not like 'off-%' limit 1").fetchone()
    offspotify.insert_track(con, pid, 0, 'Imaginary Song', known['name'].upper(), '', '')
    artists = [r[0] for r in con.execute("select artist_id from track_artist ta join track t using(track_id) where t.name = 'Imaginary Song'")]
    assert artists == [known['artist_id']]


def test_the_same_video_on_two_nights_is_one_track(con):
    shows = [r[0] for r in con.execute("select playlist_id from playlist where date is not null limit 2")]
    for pid in shows:
        offspotify.insert_track(con, pid, 0, 'Imaginary Song', 'Nobody Known', 'https://www.youtube.com/watch?v=abcdefghijk', '')
    assert con.execute("select count(*) from track where name = 'Imaginary Song'").fetchone()[0] == 1
    con.commit()
    h = factoids.History(path_of(con))
    assert h.show_rows(shows[1])[0]['notes'].total_plays == 2


def test_remove_closes_the_gap_and_leaves_no_litter(con):
    pid = a_show(con)
    before = offspotify.show_tracks(con, pid)
    counts = lambda: [con.execute(f"select count(*) from {t} where spotify_id like 'off-%'").fetchone()[0]
                      for t in ('track', 'artist', 'album')]
    start = counts()
    offspotify.insert_track(con, pid, 2, 'Imaginary Song', 'Nobody Known', '', '', 'An Album')
    assert counts() == [n + 1 for n in start]
    offspotify.remove_track(con, pid, 2)
    assert offspotify.show_tracks(con, pid) == before
    assert counts() == start


def test_a_spotify_track_cant_be_removed_here(con):
    with pytest.raises(ValueError):
        offspotify.remove_track(con, a_show(con), 0)


def test_edit_keeps_the_place(con):
    pid = a_show(con)
    offspotify.insert_track(con, pid, 4, 'Imaginary Song', 'Nobody Known', '', '')
    offspotify.edit_track(con, pid, 4, 'Imaginary Song (Remix)', 'Nobody Known', '', '2:30')
    t = offspotify.show_tracks(con, pid)[4]
    assert t['name'] == 'Imaginary Song (Remix)' and t['duration_ms'] == 150000


def test_title_artist_and_length_are_needed(con):
    with pytest.raises(ValueError):
        offspotify.insert_track(con, a_show(con), 0, '', 'Somebody')
    with pytest.raises(ValueError):
        offspotify.insert_track(con, a_show(con), 0, 'Song', ' ')
    with pytest.raises(ValueError):
        offspotify.insert_track(con, a_show(con), 0, 'Song', 'Somebody', '', 'soon')


def test_youtube_helpers():
    assert offspotify.youtube_id('https://youtu.be/abcdefghijk?t=3') == 'abcdefghijk'
    assert offspotify.youtube_id('https://www.youtube.com/watch?list=PL1&v=abcdefghijk&t=3s') == 'abcdefghijk'
    assert offspotify.youtube_id('https://bandcamp.com/x') is None
    assert offspotify.clean_url('https://youtu.be/abcdefghijk?t=3') == 'https://www.youtube.com/watch?v=abcdefghijk'
    assert offspotify.iso_duration_ms('PT3M45S') == 225000 and offspotify.iso_duration_ms('PT1H2M3S') == 3723000
    assert offspotify.fmt_duration(225000) == '3:45' and offspotify.fmt_duration(3723000) == '1:02:03'
    assert offspotify.parse_duration('3:45') == 225000 and offspotify.parse_duration('') is None
    assert offspotify.split_title('Cool Breeze Band - Flirty (Official Video)', 'Somebody') == ('Flirty', 'Cool Breeze Band')
    assert offspotify.split_title('Never Gonna Give You Up (4K Remaster)', 'x')[0] == 'Never Gonna Give You Up'
    assert offspotify.split_title('Flirty', 'Cool Breeze Band - Topic') == ('Flirty', 'Cool Breeze Band')


def test_jobs_that_ask_spotify_skip_made_up_ids(con):
    pid = a_show(con)
    offspotify.insert_track(con, pid, 0, 'Imaginary Song', 'Nobody Known', '', '', 'An Album')
    import models
    session = models.get_session(path_of(con), create_all=False)
    # what fill_in_albums would send to Spotify: no album-less made-up track among them
    from models import Track
    sent = [t.spotify_id for t in session.query(Track).filter(Track.album == None, Track.spotify_id.notlike(models.OFF_SPOTIFY + '%'))]
    assert not any(s.startswith('off-') for s in sent)


# --- Spotify tracks, new shows, DJs ---------------------------------------------------------------------------------

TID, AID, ALID = 'T' * 22, 'A' * 22, 'L' * 22


class FakeSpotify:
    """Enough of Spotify's API for adding a track: tracks, artists, albums, search."""
    artist = {'id': AID, 'name': 'Fake Band', 'external_urls': {'spotify': f'https://open.spotify.com/artist/{AID}'},
              'popularity': 40, 'followers': {'total': 123}, 'images': [], 'genres': ['fake rock']}
    album = {'id': ALID, 'name': 'Fake Album', 'images': [], 'label': 'Fake Records', 'popularity': 30, 'release_date': '1999-01-01',
             'release_date_precision': 'day', 'album_type': 'album', 'total_tracks': 10, 'artists': [artist],
             'external_ids': {'upc': '123'}, 'copyrights': []}
    track = {'id': TID, 'name': 'Fake Song', 'duration_ms': 200000, 'explicit': False, 'popularity': 20, 'preview_url': None,
             'external_ids': {'isrc': 'XX1234567890'}, 'external_urls': {'spotify': f'https://open.spotify.com/track/{TID}'},
             'artists': [artist], 'album': album}

    def __init__(self):
        self._sp = self
    def tracks(self, ids): return [dict(self.track) for i in ids if i == TID]
    def artists(self, ids): return [dict(self.artist) for i in ids]
    def albums(self, ids): return [dict(self.album) for i in ids]
    def search(self, q, type, limit): return {'tracks': {'items': [self.track]}}


@pytest.fixture
def spotify(monkeypatch):
    fake = FakeSpotify()
    monkeypatch.setattr(offspotify, 'spotify_client', lambda: fake)
    return fake


def test_a_spotify_track_joins_a_show_with_its_artist_and_album(con, spotify):
    pid = a_show(con)
    n = len(offspotify.show_tracks(con, pid))
    con.commit()
    offspotify.add_spotify_track(path_of(con), pid, 2, f'https://open.spotify.com/track/{TID}?si=abc')
    tracks = offspotify.show_tracks(con, pid)
    assert len(tracks) == n + 1 and tracks[2]['name'] == 'Fake Song' and not tracks[2]['off']
    assert tracks[2]['artists'] == 'Fake Band' and tracks[2]['album'] == 'Fake Album'
    assert con.execute("select count(*) from artist where spotify_id = ?", (AID,)).fetchone()[0] == 1


def test_search_and_what_isnt_a_track(con, spotify):
    assert offspotify.search_spotify('fake band fake song')[0]['name'] == 'Fake Song'
    assert offspotify.search_spotify(f'spotify:track:{TID}')[0]['artists'] == 'Fake Band'
    with pytest.raises(ValueError):
        offspotify.add_spotify_track(path_of(con), a_show(con), 0, 'not a track')


def test_a_new_show_reads_like_the_old_ones(con):
    pid = offspotify.create_show(con, '2030-01-02', note='Heath was new.', image_credit='Blue jay by Somebody')
    desc = con.execute("select description from playlist where playlist_id = ?", (pid,)).fetchone()[0]
    assert desc == 'What we played for each other on 1/2/2030. Heath was new. Playlist image: Blue jay by Somebody'
    with pytest.raises(ValueError):
        offspotify.create_show(con, '2030-01-02')
    with pytest.raises(ValueError):
        offspotify.create_show(con, 'soon')
    offspotify.insert_track(con, pid, 0, 'Imaginary Song', 'Nobody Known', '', '3:00')
    con.commit()
    h = factoids.History(path_of(con))
    assert h.show_caption(h.pid_by_date[__import__('datetime').date(2030, 1, 2)]) == {'note': 'Heath was new.', 'image': 'Blue jay by Somebody'}


def test_who_picked_a_track(con):
    pid = a_show(con)
    dj = con.execute("insert into dj (name, slug) values ('Pat', 'pat')").lastrowid
    con.execute("insert into show_dj (playlist_id, dj_id, sequence) values (?, ?, 0)", (pid, dj))
    offspotify.insert_track(con, pid, 1, 'Imaginary Song', 'Nobody Known', '', '', '', dj)
    offspotify.set_dj(con, pid, 0, dj)
    tracks = offspotify.show_tracks(con, pid)
    assert [t['dj_id'] for t in tracks[:3]] == [dj, dj, None]
    assert {'dj_id': dj, 'name': 'Pat'} in offspotify.show_djs(con, pid)
    offspotify.insert_track(con, pid, 0, 'Another', 'Nobody Known')  # the shift keeps who picked what
    assert [t['dj_id'] for t in offspotify.show_tracks(con, pid)[:4]] == [None, dj, dj, None]
    offspotify.set_dj(con, pid, 0, None)


# --- show details: DJs (confirmed before creating), note and credit ---------------------------------------------------

def test_dj_names_are_matched_not_duplicated(con):
    pid = a_show(con)
    people = {r['name'] for r in con.execute("select name from dj")}
    assert {'Heath', 'Joe'} <= people
    found = offspotify.check_djs(con, ['heath', 'Chris', 'Hether'])
    assert found[0]['name'] == 'Heath' and found[0]['dj_id']            # spelled as in the database
    assert found[1]['name'] == 'Chris' and found[1]['dj_id']
    assert found[2]['dj_id'] is None and 'Heath' in found[2]['similar']  # "did you mean"


def test_a_new_dj_needs_confirming(con):
    pid = a_show(con)
    before = [d['name'] for d in offspotify.show_djs(con, pid)]
    with pytest.raises(offspotify.NewDJs) as e:
        offspotify.set_show_djs(con, pid, before + ['Zelda'])
    assert e.value.names == ['Zelda']
    assert [d['name'] for d in offspotify.show_djs(con, pid)] == before        # nothing changed
    offspotify.set_show_djs(con, pid, before + ['Zelda'], create=True)
    assert [d['name'] for d in offspotify.show_djs(con, pid)] == before + ['Zelda']
    assert con.execute("select slug from dj where name = 'Zelda'").fetchone()[0] == 'zelda'


def test_someone_joins_mid_show_and_a_removed_dj_loses_their_picks(con):
    pid = a_show(con)
    before = [d['name'] for d in offspotify.show_djs(con, pid)]
    with pytest.raises(offspotify.NewDJs):
        offspotify.add_show_dj(con, pid, 'Zelda')
    zelda = offspotify.add_show_dj(con, pid, 'Zelda', create=True)
    assert offspotify.add_show_dj(con, pid, 'zelda') == zelda                    # already there: no repeat
    assert [d['name'] for d in offspotify.show_djs(con, pid)] == before + ['Zelda']
    offspotify.set_dj(con, pid, 0, zelda)
    offspotify.set_show_djs(con, pid, before)                                    # Zelda leaves the list
    assert offspotify.show_tracks(con, pid)[0]['dj_id'] is None
    assert con.execute("select count(*) from dj where name = 'Zelda'").fetchone()[0] == 0


def test_note_and_credit_round_trip(con):
    pid = offspotify.create_show(con, '2030-01-02', note='Heath was new.', image_credit='Blue jay by Somebody')
    assert offspotify.show_meta(con, pid)['note'] == 'Heath was new.'
    offspotify.update_show(con, pid, 'Heath was new & Maura came.', 'Heron by Another')
    meta = offspotify.show_meta(con, pid)
    assert (meta['note'], meta['credit']) == ('Heath was new & Maura came.', 'Heron by Another')
    offspotify.update_show(con, pid, '', '')
    assert con.execute("select description from playlist where playlist_id = ?", (pid,)).fetchone()[0] == \
        'What we played for each other on 1/2/2030.'


def test_an_old_show_without_the_usual_opening_keeps_its_note(con):
    pid = con.execute("select playlist_id from playlist where description like '%you&#x27;ll have to imagine%' or "
                      "description like '%imagine%' limit 1").fetchone()[0]
    note = offspotify.show_meta(con, pid)['note']
    assert 'imagine' in note.lower()
    offspotify.update_show(con, pid, note, offspotify.show_meta(con, pid)['credit'])
    assert offspotify.show_meta(con, pid)['note'] == note


def test_the_page_asks_before_creating_djs(con, monkeypatch, tmp_path):
    import add_web
    monkeypatch.setattr(add_web, 'DB', path_of(con))
    client = add_web.app.test_client()
    form = {'date': '2030-02-03', 'djs': 'Heath, Zelda'}
    r = client.post('/api/show', data=form)
    assert r.status_code == 409 and r.get_json()['confirm_new_djs'] == ['Zelda']
    assert not con.execute("select 1 from playlist where date = '2030-02-03'").fetchone()   # nothing made yet
    r = client.post('/api/show', data={**form, 'create': '1'})
    assert r.get_json()['ok']
    pid = r.get_json()['playlist_id']
    assert [d['name'] for d in client.get(f'/api/show/{pid}').get_json()['djs']] == ['Heath', 'Zelda']
    r = client.post(f'/api/show/{pid}/meta', data={'djs': 'Heath, Zelda, Maura', 'note': 'n', 'credit': 'c'})
    assert r.get_json()['ok']
    assert client.get(f'/api/show/{pid}').get_json()['meta']['note'] == 'n'


def test_the_pages_script_parses():
    """add_web's page is one big string with JavaScript in it; a stray apostrophe breaks the whole page."""
    import re
    import subprocess
    import tempfile
    shutil_which = shutil.which('node')
    if not shutil_which:
        pytest.skip('no node to check the script with')
    import add_web
    script = re.search(r'<script>(.*)</script>', add_web.PAGE, re.S).group(1)
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
        f.write(script)
    result = subprocess.run([shutil_which, '--check', f.name], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_show_rows_say_who_picked(con):
    pid = a_show(con)
    dj = con.execute("select dj_id, slug from dj join show_dj using(dj_id) where playlist_id = ? limit 1", (pid,)).fetchone()
    con.execute("update playlist_track set dj_id = ? where playlist_id = ? and sequence = 1", (dj['dj_id'], pid))
    con.commit()
    rows = factoids.History(path_of(con)).show_rows(pid)
    assert rows[1]['picker']['slug'] == dj['slug']
    assert rows[0]['picker'] is None and all(r['picker'] is None for r in rows[2:])


def test_the_show_page_has_a_picked_by_column_only_where_picks_are_known():
    import app as site
    c = site.app.test_client()
    h = factoids.get_history()
    with_picks = next((h.show_dates[p] for p in h.show_tracks if any(h.show_picks[p])), None)
    assert with_picks, 'the committed database has no show with picks'
    page = c.get(f'/playlist/{with_picks}').get_data(as_text=True)
    assert '<th class="picker">Picked by</th>' in page and 'class="picker"' in page
    without = next(h.show_dates[p] for p in h.show_tracks if not any(h.show_picks[p]) and h.show_room(p))
    other = c.get(f'/playlist/{without}').get_data(as_text=True)
    assert 'Picked by' not in other and 'know who picked which track' in other
    assert 'Who picked each track is in the table' in page


def test_a_note_edit_keeps_an_opening_that_names_who_played(con):
    pid = a_show(con)
    con.execute("update playlist set description = ? where playlist_id = ?",
                ('What Heath &amp; Joe played for each other on 3/4/2021. Hi. Playlist image: A bird by B', pid))
    assert offspotify.show_meta(con, pid)['note'] == 'Hi.'
    offspotify.update_show(con, pid, 'Hello.', 'A bird by B')
    text = con.execute("select description from playlist where playlist_id = ?", (pid,)).fetchone()[0]
    assert text == 'What Heath & Joe played for each other on 3/4/2021. Hello. Playlist image: A bird by B'


def test_a_hand_entered_year_counts_for_song_age_and_survives_an_edit(con):
    pid = a_show(con)
    offspotify.insert_track(con, pid, 0, 'Imaginary Song', 'Nobody Known', '', '3:00', year='1965')
    con.commit()
    h = factoids.History(path_of(con))
    tid = h.show_tracks[pid][0]
    assert h.release_year(tid) == 1965 and h.track_released[tid][1] == 'entered'
    assert offspotify.show_tracks(con, pid)[0]['year'] == 1965
    offspotify.edit_track(con, pid, 0, 'Imaginary Song', 'Nobody Known', '', '3:00', year='1966')
    assert offspotify.show_tracks(con, pid)[0]['year'] == 1966
    offspotify.edit_track(con, pid, 0, 'Imaginary Song', 'Nobody Known', '', '3:00')
    assert offspotify.show_tracks(con, pid)[0]['year'] is None


def test_a_bad_year_is_refused(con):
    pid = a_show(con)
    for bad in ('65', 'abcd', '1700', '3000'):
        with pytest.raises(ValueError):
            offspotify.insert_track(con, pid, 0, 'Imaginary Song', 'Nobody Known', year=bad)
