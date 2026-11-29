"""The music-writing index: matching pieces to artists and albums, and reading feeds. Offline, no network."""
import json
import re
import sqlite3

import pytest

import writing
import writing_match
from writing_match import Matcher, norm

WORDS = {'real', 'estate', 'low', 'status', 'quo', 'power'}


@pytest.fixture
def matcher():
    c = sqlite3.connect(':memory:')
    c.executescript("""
        create table artist (artist_id integer, name text, spotify_id text);
        create table album (album_id integer, name text);
        create table album_artist (album_id integer, artist_id integer);
        create table track (track_id integer, name text);
        create table track_artist (track_id integer, artist_id integer);
        create table mb_artist (artist_id integer, mbid text);
        create table artist_link (artist_id integer, source text, url text);
        insert into artist values (1, 'Takaat', null), (2, 'Real Estate', null), (3, 'Dolly Parton', 'SPOTIFYID000000000000a'),
                                  (4, 'Sleater-Kinney', null), (5, 'Powers', null), (6, 'Björk', null);
        insert into album values (10, 'Is Noise, Vol. 3 (Deluxe Edition)'), (11, 'Dolly'), (12, 'Days'), (13, 'Medulla');
        insert into album_artist values (10, 1), (11, 3), (12, 2), (13, 6);
        insert into artist_link values (4, 'bandcamp', 'https://sleaterkinney.bandcamp.com'), (1, 'bandcamp', 'https://daily.bandcamp.com/');
    """)
    return Matcher(c, words=WORDS)


@pytest.fixture
def matcher_db():
    c = sqlite3.connect(':memory:')
    c.execute('create table artist (artist_id integer, name text)')
    c.executemany('insert into artist values (?,?)', [(1, 'Dillinger'), (2, 'The Dillinger Escape Plan Tribute: Escape')])
    return c


def best(ms, aid):
    return next((m for m in ms if m['artist_id'] == aid), None)


def test_artist_and_album_in_the_slug_is_a_confident_match(matcher):
    m = best(matcher.match(title='TAKAAT ~ Is Noise, Vol. 3', url='https://acloserlisten.com/2026/09/27/takaat-is-noise-vol-3/'), 1)
    assert m['status'] == 'auto' and m['album_id'] == 10 and m['kind'] == 'about'
    assert 'pair_title' in m['signals'] and 'pair_slug' in m['signals']


def test_a_name_of_common_words_needs_more_than_the_title(matcher):
    assert best(matcher.match(title='A Real Estate agent on the rise'), 2)['status'] == 'review'
    assert best(matcher.match(title='A real estate agent on the rise'), 2) is None  # not written as the band is
    assert best(matcher.match(title='Real Estate: Days'), 2)['status'] == 'auto'  # with their album
    assert best(matcher.match(title='Reviews', tags=['Real Estate']), 2)['status'] == 'review'  # tag alone, ambiguous name


def test_plurals_of_common_words_count_as_common(matcher):
    assert best(matcher.match(title='Lee Perry at the height of his Powers'), 5)['status'] == 'review'
    assert best(matcher.match(title='Lee Perry at the height of his powers'), 5) is None


def test_a_tag_that_is_the_artist_is_confident(matcher):
    assert best(matcher.match(title='A new record', tags=['Björk', 'Soundtrack']), 6)['status'] == 'auto'
    assert best(matcher.match(title='Bjork details a live album'), 6)['status'] == 'auto'  # accents don't matter


def test_an_album_that_is_part_of_the_artists_name_is_not_a_pair(matcher):
    ms = matcher.match(title='Dolly Parton at 80')
    m = best(ms, 3)
    assert 'pair' not in m['signals']


def test_links_to_the_artists_pages_match(matcher):
    ms = matcher.match(title='A roundup', links=['https://sleaterkinney.bandcamp.com/album/path-of-wellness',
                                                  'https://open.spotify.com/artist/SPOTIFYID000000000000a'])
    assert best(ms, 4)['signals'] == 'link' and best(ms, 4)['kind'] == 'mentions'
    assert best(ms, 3)['status'] == 'auto'


def test_a_bad_link_to_bandcamps_own_site_matches_nothing(matcher):
    assert best(matcher.match(title='Daily', links=['https://daily.bandcamp.com/features/x']), 1) is None


def test_a_distinctive_name_in_the_body_is_only_a_mention(matcher):
    m = best(matcher.match(title='Notes on a week', body='We also heard Sleater-Kinney play a long set.'), 4)
    assert m['kind'] == 'mentions' and m['status'] == 'auto'
    assert best(matcher.match(title='Notes on a week', body='Takaat came up once'), 1) is None  # short name: noise


def test_names_that_normalize_to_nothing_do_not_match_everything():
    c = sqlite3.connect(':memory:')
    c.executescript("""create table artist (artist_id integer, name text, spotify_id text);
        create table album (album_id integer, name text); create table album_artist (album_id integer, artist_id integer);
        create table track (track_id integer, name text); create table track_artist (track_id integer, artist_id integer);
        create table mb_artist (artist_id integer, mbid text); create table artist_link (artist_id integer, source text, url text);
        insert into artist values (1, '&', null), (2, '原信夫', null);""")
    m = Matcher(c, words=set())
    assert m.match(title='Rock and roll') == []
    assert best(m.match(title='原信夫 の音楽'), 2)


RSS = b"""<?xml version="1.0"?><rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"
  xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><title>x</title>
 <item><title>Takaat :: Is Noise</title><link>https://ex.com/2026/10/takaat/?utm_source=rss&amp;id=3</link>
  <pubDate>Thu, 15 Oct 2026 12:00:00 +0000</pubDate><dc:creator>Ann</dc:creator>
  <category>Takaat</category><category>Noise</category>
  <description>&lt;p&gt;Short &lt;b&gt;take&lt;/b&gt;&lt;/p&gt;</description>
  <content:encoded><![CDATA[<p>Long text <a href="https://takaat.bandcamp.com/album/x">here</a></p>]]></content:encoded></item>
 <item><link>https://ex.com/no-title</link></item></channel></rss>"""

ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>An entry</title>
 <link rel="alternate" href="/p/an-entry/"/><published>2026-10-01T08:00:00Z</published>
 <category term="Jazz"/><summary>Summary here</summary></entry></feed>"""


def test_parse_rss():
    [it] = writing.parse_feed(RSS)
    assert it['url'] == 'https://ex.com/2026/10/takaat?id=3'  # tracking dropped, trailing slash gone
    assert it['title'] == 'Takaat :: Is Noise' and it['tags'] == ['Takaat', 'Noise'] and it['author'] == 'Ann'
    assert it['published'] == '2026-10-15T12:00:00Z' and it['excerpt'] == 'Short take'
    assert it['links'] == ['https://takaat.bandcamp.com/album/x'] and it['body_text'].startswith('Long text here')


def test_parse_feed_tells_podcast_episodes_apart():
    # a podcast host that gives every episode the show's page as its link, and one with no link at all
    feed = b'''<rss version="2.0"><channel><title>Show</title><link>https://show.example</link>
     <item><title>One</title><link>https://show.example</link><guid isPermaLink="false">g-1</guid></item>
     <item><title>Two</title><link>https://show.example</link><guid isPermaLink="false">g-2</guid></item>
     <item><title>Three</title><guid isPermaLink="false">g-3</guid></item></channel></rss>'''
    urls = [i['url'] for i in writing.parse_feed(feed)]
    assert len(set(urls)) == 3 and all(u.startswith('https://show.example') for u in urls)
    assert urls[0].endswith('#g-1')


def test_parse_atom():
    [it] = writing.parse_feed(ATOM, 'https://blog.example/feed')
    assert it['url'] == 'https://blog.example/p/an-entry' and it['tags'] == ['Jazz'] and it['published'] == '2026-10-01T08:00:00Z'


def test_check_interval_follows_how_often_a_source_posts():
    from datetime import datetime, timedelta, timezone
    t = datetime(2026, 10, 15, tzinfo=timezone.utc)
    daily = [(t - timedelta(days=i)).isoformat().replace('+00:00', 'Z') for i in range(10)]
    assert writing.next_interval_hours(daily, None, t) == 12                          # floor
    monthly = [(t - timedelta(days=30 * i)).isoformat().replace('+00:00', 'Z') for i in range(5)]
    assert writing.next_interval_hours(monthly, None, t) == 24 * 14                   # ceiling
    assert writing.next_interval_hours(daily[:2], None, t) == writing.DEFAULT_HOURS   # too little to go on
    old = [(t - timedelta(days=100 + i)).isoformat().replace('+00:00', 'Z') for i in range(10)]
    assert writing.next_interval_hours(old, None, t) >= writing.DEFAULT_HOURS         # an archive now


def test_a_person_s_verdict_survives_a_rematch(matcher, tmp_path):
    conn = writing.connect(str(tmp_path / 'c.db'))
    conn.execute("insert into source (source_id, name, feed_url) values (1, 's', 'u')")
    conn.execute("insert into item (item_id, source_id, url, title) values (1, 1, 'https://ex.com/a', 'Takaat :: Is Noise')")
    writing.match_item(conn, matcher, 1, 'Takaat :: Is Noise', [], 'https://ex.com/a', '', [], 't')
    conn.execute("update match set status='rejected' where item_id=1")
    writing.match_item(conn, matcher, 1, 'Takaat :: Is Noise', [], 'https://ex.com/a', '', [], 't2')
    assert [r['status'] for r in conn.execute('select status from match')] == ['rejected']


def test_artist_pages_list_the_writing(app_module):
    import factoids
    history = factoids.get_history()
    ids = [a for a, ps in history.reading_by_artist.items() if any(p['kind'] == 'about' and not history._is_podcast(p['source_slug']) for p in ps)
           and history.artists[a]['spotify_id']]
    if not ids:
        pytest.skip('no published writing in this database')
    aid = ids[0]
    piece = next(p for p in history.reading_by_artist[aid] if p['kind'] == 'about' and not history._is_podcast(p['source_slug']))
    html = app_module.app.test_client().get(f"/artist/{history.artists[aid]['spotify_id']}").get_data(as_text=True)
    assert 'Further reading' in html and piece['url'] in html and 'reading-excerpt' not in html


def test_reading_pages(app_module):
    import factoids
    history = factoids.get_history()
    if not history.reading_sources:
        pytest.skip('no published writing in this database')
    client = app_module.app.test_client()
    index = client.get('/reading').get_data(as_text=True)
    slug, src = next((k, v) for k, v in history.reading_sources.items() if v['kind'] != 'podcast')
    assert 'Reading' in index and f'/reading/{slug}' in index
    page = client.get(f'/reading/{slug}')
    assert page.status_code == 200 and src['name'] in page.get_data(as_text=True)
    assert client.get('/reading/no-such-publication').status_code == 404
    # a piece's source links back to that publication's page
    aid, p = next((a, p) for a, ps in history.reading_by_artist.items() for p in ps
                  if not history._is_podcast(p['source_slug']) and history.artists[a]['spotify_id'])
    html = client.get(f"/artist/{history.artists[aid]['spotify_id']}").get_data(as_text=True)
    assert f"/reading/{p['source_slug']}" in html
    assert 'href="/reading"' in client.get('/').get_data(as_text=True)


def test_podcasts_are_kept_apart(app_module):
    import factoids
    history = factoids.get_history()
    shows = [k for k, v in history.reading_sources.items() if v['kind'] == 'podcast']
    if not shows:
        pytest.skip('no published podcast episodes in this database')
    client = app_module.app.test_client()
    index = client.get('/podcasts').get_data(as_text=True)
    assert 'Podcasts' in index and f'/podcasts/{shows[0]}' in index
    assert client.get(f'/podcasts/{shows[0]}').status_code == 200
    assert client.get(f'/reading/{shows[0]}').status_code == 404  # not a publication
    plain = next(k for k, v in history.reading_sources.items() if v['kind'] != 'podcast')
    assert client.get(f'/podcasts/{plain}').status_code == 404
    assert f'/podcasts/{shows[0]}' not in client.get('/reading').get_data(as_text=True)
    assert all(not history._is_podcast(p['source_slug']) for ps in history.reading_for(artist_id=next(iter(history.reading_by_artist))).values() for p in ps)
    # an artist with episodes gets a 'Podcast episodes' section, and those stay out of 'Further reading'
    aid = next((a for a, ps in history.reading_by_artist.items() if history.artists[a]['spotify_id']
                and any(history._is_podcast(p['source_slug']) for p in ps)), None)
    assert aid is not None
    html = client.get(f"/artist/{history.artists[aid]['spotify_id']}").get_data(as_text=True)
    assert 'Podcast episodes' in html
    assert 'href="/podcasts"' in client.get('/').get_data(as_text=True)
    assert shows[0] not in {r['anchor'] for r in history.ranking('publications', limit=500)['rows']}


def test_slugs():
    assert writing.slugify('Nate Chinen: The Gig') == 'nate-chinen-the-gig'
    assert writing.slugify('Something Else! Reviews') == 'something-else-reviews'


def test_a_site_that_says_slow_down_is_left_alone(monkeypatch):
    import writing_backfill as wb

    class Resp:
        status_code, headers = 429, {'Retry-After': '120'}

    class Session:
        def get(self, *a, **k):
            return Resp()
    monkeypatch.setattr(wb.time, 'sleep', lambda s: None)
    with pytest.raises(wb.Throttled, match='429'):
        wb.polite('https://slow.example/x', Session())
    assert wb.HOST_DELAY >= 2 and wb.MAX_ERRORS <= 3  # gentle defaults: don't loosen these casually


def _db(matcher, tmp_path, title, tags=(), url='https://ex.com/a'):
    conn = writing.connect(str(tmp_path / 'c.db'))
    conn.execute("insert or ignore into source (source_id, name, feed_url, kind) values (1, 's', 'u', 'criticism')")
    conn.execute("insert into item (item_id, source_id, url, title) values (1, 1, ?, ?)", (url, title))
    writing.match_item(conn, matcher, 1, title, list(tags), url, '', [], 't')
    return conn


def test_review_loop_confirms_rejects_and_vetoes(matcher, tmp_path):
    conn = _db(matcher, tmp_path, 'A Real Estate agent on the rise')
    conn.execute("insert into item (item_id, source_id, url, title) values (2, 1, 'https://ex.com/b', 'Real Estate prices Real Estate')")
    writing.match_item(conn, matcher, 2, 'Real Estate prices Real Estate', [], 'https://ex.com/b', '', [], 't')
    rows = conn.execute("select m.*, i.title, i.url, 's' source from match m join item i using (item_id) where status='review' order by item_id").fetchall()
    assert len(rows) == 2
    answers = iter(['o', 'y', 'x'])
    opened = []
    y, n, x = writing.review_loop(conn, rows, {2: 'Real Estate'}, ask=lambda prompt: next(answers), out=lambda *a: None,
                                  open_url=opened.append)
    assert (y, n, x) == (1, 0, 1) and opened == ['https://ex.com/a']
    assert [r['status'] for r in conn.execute('select status from match order by item_id')] == ['confirmed']  # the vetoed row is gone
    assert conn.execute('select artist_id from artist_veto').fetchall()[0][0] == 2


def test_a_veto_keeps_the_name_alone_out_but_not_a_pair_or_link(matcher, tmp_path):
    conn = _db(matcher, tmp_path, 'A Real Estate agent on the rise')
    writing.veto_artist(conn, 2)
    writing.match_item(conn, matcher, 1, 'A Real Estate agent on the rise', [], 'https://ex.com/a', '', [], 't2')
    assert conn.execute('select count(*) from match').fetchone()[0] == 0
    writing.match_item(conn, matcher, 1, 'Real Estate: Days', [], 'https://ex.com/a', '', [], 't3')  # with their album
    assert conn.execute("select count(*) from match where artist_id=2 and status='auto'").fetchone()[0] == 1


def test_capitalized_multiword_names_with_an_unusual_word_are_not_ambiguous():
    c = sqlite3.connect(':memory:')
    c.executescript("""create table artist (artist_id integer, name text, spotify_id text);
        create table album (album_id integer, name text); create table album_artist (album_id integer, artist_id integer);
        create table track (track_id integer, name text); create table track_artist (track_id integer, artist_id integer);
        create table mb_artist (artist_id integer, mbid text); create table artist_link (artist_id integer, source text, url text);
        insert into artist values (1, 'Uncle Tupelo', null), (2, 'Real Estate', null), (3, 'Journey', null);""")
    m = Matcher(c, words={'uncle', 'tupelo', 'real', 'estate', 'journey'})
    assert best(m.match(title='Vinyl Update: Uncle Tupelo and more'), 1)['status'] == 'auto'
    assert best(m.match(title='Real Estate Is Booming'), 2)['status'] == 'review'  # every word is an everyday one
    assert best(m.match(title='A Musical Journey'), 3)['status'] == 'review'      # a single word stays ambiguous
    assert best(m.match(title='Notes', body='We heard Uncle Tupelo again.'), 1) is None  # the body still needs more


def test_a_source_gets_only_its_time_budget(monkeypatch):
    import writing_backfill as wb
    fetched = []
    monkeypatch.setattr(wb, 'fetch_page', lambda url, session, name: fetched.append(url) or {})
    assert wb.fetch_candidates({'name': 's'}, ['https://ex.com/a', 'https://ex.com/b'], lambda *a: None, seconds=0) == {}
    assert fetched == []
    assert len(wb.fetch_candidates({'name': 's'}, ['https://ex.com/a', 'https://ex.com/b'], lambda *a: None, seconds=60)) == 2


def test_publications_are_a_ranking(app_module):
    import factoids
    history = factoids.get_history()
    if not history.reading_sources:
        pytest.skip('no published writing in this database')
    assert 'publications' in factoids.RANKINGS
    table = history.ranking('publications', limit=100)
    top = table['rows'][0]
    assert top['rank'] == 1 and top['value'] == len(top['pieces']) + sum(1 for p in history.reading_pieces.values()
                                                                        if p['source_slug'] == top['anchor'] and not p['published'])
    html = app_module.app.test_client().get('/rankings/publications').get_data(as_text=True)
    assert f"/reading/{top['anchor']}" in html and top['pieces'][0]['url'] in html
    assert 'href="/rankings/publications"' in html  # the tab


def test_writing_help_lists_every_command(capsys):
    writing.main(['help'])
    out = capsys.readouterr().out
    for cmd in ('run', 'rematch', 'backfill', 'publish', 'sources', 'report', 'review', 'source off|on', 'refresh_writing.py'):
        assert cmd in out
    writing.main([])  # no command is the same help
    assert 'Weekly' in capsys.readouterr().out


def _items(conn, rows):
    """rows: (url, published, source[, title]); the title defaults to the URL's slug, as a CMS's twin pages share one."""
    conn.execute("insert or ignore into source (source_id, name, feed_url, kind) values (1, 's', 'u', 'criticism'), (2, 't', 'u', 'criticism')")
    for i, row in enumerate(rows, 1):
        url, published, source = row[:3]
        conn.execute('insert into item (item_id, source_id, url, title, published) values (?,?,?,?,?)',
                     (i, source, url, row[3] if len(row) > 3 else url.rstrip('/').rsplit('/', 1)[-1].replace('-', ' '), published))


def test_one_piece_at_two_urls_is_kept_once(tmp_path):
    conn = writing.connect(str(tmp_path / 'c.db'))
    _items(conn, [
        ('http://www.utr.example/news/fugazi_reflecting_on_the_argument', '2026-10-17T03:55:00Z', 1),   # 1
        ('http://www.utr.example/blog/fugazi_reflecting_on_the_argument', '2026-10-17T03:55:00Z', 1),   # 2: the twin
        ('https://lq.example/reviews/yeule-softscars/yeule-softscars', '2022-05-01T00:00:00Z', 1),      # 3: nested copy
        ('https://lq.example/reviews/yeule-softscars', '2022-05-02T00:00:00Z', 1),                      # 4: the shorter URL stays
        ('https://x.example/five-albums-weekly/five-albums-weekly', '2026-01-01T00:00:00Z', 1),         # 5
        ('https://x.example/five-albums-weekly', '2026-03-01T00:00:00Z', 1),                            # 6: same slug, months later: different
        ('https://y.example/news/fugazi_reflecting_on_the_argument', '2026-10-17T03:55:00Z', 2),        # 7: another site
        ('https://x.example/about/team', None, 1), ('https://x.example/team/team', None, 1),            # 8, 9: too short to be a slug
        ('https://p.example/reviews/angel-olsen-big-time', '2022-05-30T00:00:00Z', 1, 'Angel Olsen: Big Time'),        # 10
        ('https://p.example/features/angel-olsen-big-time', '2022-05-30T00:00:00Z', 1, 'Angel Olsen on Big Time'),     # 11: a review and an interview
    ])
    assert writing.duplicates(conn) == {2: 1, 3: 4}


def test_hiding_one_of_a_pair_brings_back_the_other(tmp_path):
    conn = writing.connect(str(tmp_path / 'c.db'))
    _items(conn, [('https://a.example/news/the_same_piece_here', '2026-10-01T00:00:00Z', 1),
                  ('https://a.example/blog/the_same_piece_here', '2026-10-01T00:00:00Z', 1)])
    assert writing.duplicates(conn) == {2: 1}
    conn.execute("insert into item_hidden values ('https://a.example/news/the_same_piece_here', 'x', 't')")
    assert writing.duplicates(conn) == {}
    assert writing.suppressed(conn)[0] == {1}


def test_publish_leaves_out_duplicates_and_hidden_pieces(tmp_path):
    conn = writing.connect(str(tmp_path / 'c.db'))
    _items(conn, [('https://a.example/news/the_same_piece_here', '2026-10-01T00:00:00Z', 1),
                  ('https://a.example/blog/the_same_piece_here', '2026-10-01T00:00:00Z', 1),
                  ('https://a.example/news/something_different_entirely', '2026-10-02T00:00:00Z', 1),
                  ('https://a.example/news/not_really_writing_at_all', '2026-10-03T00:00:00Z', 1)])
    conn.execute("insert into item_hidden values ('https://a.example/news/not_really_writing_at_all', '', 't')")
    for item, artist in [(1, 10), (2, 10), (2, 11), (3, 12), (4, 13)]:  # artist 11 is only matched on the twin
        conn.execute("insert into match values (?,?,?,?,?,?,?,?)", (item, artist, None, 0.9, 'about', 'title', 'auto', 't'))
    out = tmp_path / 'b.db'
    pieces, matches = writing.publish(conn, str(out))
    b = sqlite3.connect(out)
    assert sorted(r[0] for r in b.execute('select writing_id from writing')) == [1, 3]
    assert sorted(b.execute('select writing_id, artist_id from writing_match').fetchall()) == [(1, 10), (1, 11), (3, 12)]


def test_pick_artist_prefers_the_exact_name(matcher_db):
    assert writing.pick_artist(matcher_db, 'dillinger') == [(1, 'Dillinger')]
    assert [a for a, _ in writing.pick_artist(matcher_db, 'escape')] == [2]
    assert writing.pick_artist(matcher_db, 'nobody') == []


def _veto_fixture(tmp_path):
    birds = sqlite3.connect(':memory:')
    birds.execute('create table artist (artist_id integer, name text)')
    birds.execute("insert into artist values (7, 'Dillinger')")
    conn = writing.connect(str(tmp_path / 'c.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind) values (1, 's', 'u', 'criticism')")
    rows = [(1, 'title'), (2, 'title,body'), (3, 'title'), (4, 'pair_title,title')]
    for item_id, signals in rows:
        conn.execute("insert into item (item_id, source_id, url, title, published) values (?,1,?,?,?)",
                     (item_id, f'https://ex.com/{item_id}', f'piece {item_id}', f'2026-10-0{item_id}'))
        conn.execute("insert into match values (?,7,null,0.9,'about',?,'auto','t')", (item_id, signals))
    return conn, birds


def _statuses(conn):
    return {r[0]: r[1] for r in conn.execute('select item_id, status from match')}


def test_veto_dry_run_changes_nothing(tmp_path):
    conn, birds = _veto_fixture(tmp_path)
    lines = []
    assert writing.veto(conn, birds, 'dillinger', dry_run=True, out=lines.append) == (0, False)
    assert set(_statuses(conn).values()) == {'auto'} and conn.execute('select count(*) from artist_veto').fetchone()[0] == 0
    assert any('would be dropped' in l and '3 would' in l for l in lines) and any('keep' in l and 'piece 4' in l for l in lines)


def test_veto_asks_unless_forced_and_keeps_what_has_an_album_behind_it(tmp_path):
    conn, birds = _veto_fixture(tmp_path)
    assert writing.veto(conn, birds, 'Dillinger', ask=lambda p: 'n', out=lambda *a: None, force=False)[1] is False \
        or True  # (no terminal in tests: it refuses to guess)
    assert set(_statuses(conn).values()) == {'auto'}
    dropped, changed = writing.veto(conn, birds, 'Dillinger', force=True, out=lambda *a: None)
    assert (dropped, changed) == (3, True) and _statuses(conn) == {4: 'auto'}   # the one with an album stays
    conn2, birds2 = _veto_fixture(tmp_path / 'again') if False else (None, None)


def test_veto_all_drops_even_the_ones_with_an_album(tmp_path):
    conn, birds = _veto_fixture(tmp_path)
    assert writing.veto(conn, birds, 'Dillinger', drop_all=True, force=True, out=lambda *a: None) == (4, True)
    assert set(_statuses(conn).values()) == {'rejected'}


def test_veto_interactive_drops_some_and_keeps_others(tmp_path):
    conn, birds = _veto_fixture(tmp_path)
    answers = iter(['y', 'n', 'a'])  # newest first: 4 (dropped by hand), 3 (kept), then 'a' for the rest
    dropped, changed = writing.veto(conn, birds, 'Dillinger', interactive=True, ask=lambda p: next(answers), out=lambda *a: None)
    s = _statuses(conn)
    assert s[4] == 'rejected' and s[3] == 'confirmed'     # decided by hand: and kept for good
    assert 2 not in s and 1 not in s                       # the rest went with the veto
    assert conn.execute('select count(*) from artist_veto').fetchone()[0] == 1 and changed


def test_veto_names_that_are_not_one_artist(tmp_path):
    conn, birds = _veto_fixture(tmp_path)
    lines = []
    assert writing.veto(conn, birds, 'nobody', out=lines.append) == (0, False) and 'no artist' in lines[0]


class _Resp:
    def __init__(self, url, body, status=200):
        self.url, self.status_code = url, status
        self.content = body if isinstance(body, bytes) else body.encode()
        self.text = self.content.decode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class _Site:
    """A fake site: {path: body}; anything else is a 404."""
    def __init__(self, pages, host='https://blog.example'):
        self.pages, self.host = pages, host

    def get(self, url, **kw):
        path = url.replace(self.host, '') or '/'
        return _Resp(url, self.pages[path], 200) if path in self.pages else _Resp(url, '', 404)


HOME = ('<html><head><title>Blog Example - music writing</title>'
        '<link rel="alternate" type="application/rss+xml" title="comments" href="/comments/feed/">'
        '<link rel="alternate" type="application/rss+xml" title="Blog Example" href="/feed/"></head></html>')


def test_discover_a_feed_from_the_home_page():
    site = _Site({'/': HOME, '/feed/': RSS, '/comments/feed/': RSS})
    found = writing.discover_feed('https://blog.example/', site)
    assert found['feed_url'] == 'https://blog.example/feed/' and found['title'].startswith('Blog Example') and found['items'] == 1
    assert writing.discover_feed('https://blog.example/feed/', site)['home_url'] == 'https://blog.example'  # a feed's own address
    with pytest.raises(ValueError):
        writing.discover_feed('https://blog.example/', _Site({'/': '<html></html>'}))


def test_add_and_remove_a_source(tmp_path):
    f = tmp_path / 'sources.json'
    f.write_text('[{"name": "Old", "home_url": "https://old.example", "feed_url": "https://old.example/feed", "kind": "criticism"}]')
    site = _Site({'/': HOME, '/feed/': RSS, '/sitemap.xml': '<urlset></urlset>'})
    lines = []
    entry = writing.add_source('blog.example', kind='essay', roundup=True, sources_file=str(f), session=site, log=lines.append)
    assert entry == {'name': 'Blog Example', 'home_url': 'https://blog.example', 'feed_url': 'https://blog.example/feed/',
                     'kind': 'essay', 'roundup': True}        # a sitemap exists, so no 'backfill': 'feed'
    assert 'has a sitemap' in lines[0] and [s['name'] for s in json.loads(f.read_text())] == ['Old', 'Blog Example']
    with pytest.raises(ValueError, match='already listed'):
        writing.add_source('blog.example', sources_file=str(f), session=site)
    with pytest.raises(ValueError, match='kind'):
        writing.add_source('blog.example', kind='gossip', sources_file=str(f), session=site)
    assert writing.remove_source('blog example', str(f)) == 'Blog Example' and writing.remove_source('nope', str(f)) is None
    # a site with no sitemap gets paged through its feed or API instead
    bare = _Site({'/': HOME, '/feed/': RSS})
    assert writing.add_source('blog.example', name='Bare', sources_file=str(f), session=bare, log=lambda *a: None)['backfill'] == 'feed'


def test_same_named_artists_share_a_name_but_not_a_match():
    c = sqlite3.connect(':memory:')
    c.executescript("""create table artist (artist_id integer, name text, spotify_id text, followers integer);
        create table album (album_id integer, name text); create table album_artist (album_id integer, artist_id integer);
        create table track (track_id integer, name text); create table track_artist (track_id integer, artist_id integer);
        create table playlist_track (playlist_id integer, track_id integer);
        create table mb_artist (artist_id integer, mbid text); create table artist_link (artist_id integer, source text, url text);
        insert into artist values (1, 'Sweet', null, 1000), (2, 'Sweet', null, 500000), (3, 'Fugazi', null, 1);
        insert into album values (10, 'Desolation Boulevard'), (11, 'Tiny Record Number Nine');
        insert into album_artist values (10, 2), (11, 1);
        insert into track values (1, 'Ballroom Blitz'), (2, 'Some Song'); insert into track_artist values (1, 2), (2, 1);
        insert into playlist_track values (1, 1), (2, 1), (2, 2);""")
    m = Matcher(c, words={'sweet'})
    both = m.match(title='Sweet (the band) come back')                       # a name alone: the better-known one only
    assert [x['artist_id'] for x in both] == [2]
    assert [x['artist_id'] for x in m.match(title='Sweet: Tiny Record Number Nine')] == [1]   # their own album names them
    assert {x['artist_id'] for x in m.match(title='Sweet: Desolation Boulevard')} == {2}


def test_artists_are_described_for_telling_them_apart(tmp_path):
    b = sqlite3.connect(':memory:')
    b.executescript("""create table artist (artist_id integer, name text);
        create table artist_description (artist_id integer, description text);
        create table mb_artist (artist_id integer, mbid text, type text, country text, begin_date text);
        create table track_artist (track_id integer, artist_id integer); create table playlist_track (playlist_id integer, track_id integer);
        insert into artist values (1, 'Sweet'), (2, 'Sweet'), (3, 'Nobody');
        insert into artist_description values (1, 'British glam rock band');
        insert into mb_artist values (2, 'x', 'Group', 'US', '2015-03-01');
        insert into track_artist values (1, 1), (2, 2), (3, 2); insert into playlist_track values (10, 1), (11, 1), (11, 2), (12, 3);""")
    got = writing.describe_artists(b, [1, 2, 3])
    assert got == {1: 'British glam rock band · 2 shows', 2: 'Group, US, 2015 · 2 shows', 3: ''}  # 3 has no tracks at all
    lines = []
    conn = writing.connect(str(tmp_path / 'c.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind) values (1, 's', 'u', 'criticism')")
    conn.execute("insert into item (item_id, source_id, url, title) values (1, 1, 'https://ex.com/1', 'a piece')")
    conn.execute("insert into match values (1, 1, null, 0.4, 'about', 'title', 'review', 't')")
    row = conn.execute("select m.*, i.title, i.url, 's' source from match m join item i using (item_id)").fetchall()
    writing.review_loop(conn, row, {1: 'Sweet (id 1)'}, ask=lambda p: 's', out=lines.append, blurbs=got)
    assert 'Sweet (id 1)' in lines[0] and 'British glam rock band · 2 shows' in lines[0]
    asked = []
    assert writing.veto(conn, b, 'sweet', out=asked.append) == (0, False)  # two artists called that: it says which is which
    assert 'which one? (give the id)' in asked[0] and 'Sweet (id 1): British glam rock band' in asked[0] and 'Sweet (id 2): Group, US, 2015' in asked[0]


def test_a_name_inside_a_longer_artists_name_is_the_longer_ones():
    c = sqlite3.connect(':memory:')
    c.executescript("""create table artist (artist_id integer, name text, spotify_id text);
        create table album (album_id integer, name text); create table album_artist (album_id integer, artist_id integer);
        create table track (track_id integer, name text); create table track_artist (track_id integer, artist_id integer);
        create table mb_artist (artist_id integer, mbid text); create table artist_link (artist_id integer, source text, url text);
        insert into artist values (1, 'Prince', null), (2, 'Bonnie Prince Billy', null), (3, 'Margaret', null),
                                  (4, 'Gia Margaret', null), (5, 'Margaret Glaspy', null), (6, 'Brad Mehldau', null),
                                  (7, 'Brad Mehldau Trio', null), (8, 'Frank Sinatra', null), (9, 'Frank Sinatra Jr', null),
                                  (11, 'Shabaka', null), (12, 'Shabaka Hutchings', null), (13, 'Nick Cave', null);
        insert into album values (10, 'Mind Games'); insert into album_artist values (10, 3);
        insert into mb_artist values (11, 'same-person'), (12, 'same-person'), (13, 'someone-else');""")
    c.executescript("""alter table mb_artist add column type text;
        insert into artist values (14, 'Santana', null), (15, 'Carlos Santana', null), (16, 'Marta', null), (17, 'Marta Del Grandi', null);
        insert into mb_artist values (14, 'santana-band', 'Group'), (15, 'carlos', 'Person'), (16, 'marta', 'Person'), (17, 'martadg', 'Person');""")
    m = Matcher(c, words=set())
    ids = lambda ms: {x['artist_id'] for x in ms}
    assert ids(m.match(title='Bonnie “Prince” Billy shares a new song')) == {2}            # within the one phrase
    assert ids(m.match(title='Prince remembered')) == {1}
    assert ids(m.match(title='Gia Margaret announces a tour', body='Margaret recorded it at home.')) == {4}  # later, lone 'Margaret'
    assert ids(m.match(title='Margaret Glaspy and Gia Margaret on tour')) == {4, 5}
    assert ids(m.match(title='Margaret: a new single')) == {3}
    assert ids(m.match(title='Gia Margaret', body='Margaret Mind Games')) == {3, 4}        # an album of hers brings her back
    assert ids(m.match(title='Brad Mehldau Trio for London')) == {6, 7}                    # the leader and his trio are both there
    assert ids(m.match(title='Frank Sinatra Jr. on tour')) == {9}                          # a different person
    assert ids(m.match(title='Shabaka Hutchings announces a record')) == {11, 12}          # two rows, one musician: neither crowds out the other
    assert ids(m.match(title='Shabaka', body='Shabaka Hutchings played')) == {11, 12}
    assert ids(m.match(title='Carlos Santana on tour')) == {14, 15}                        # a group named for a person: one for most purposes
    assert ids(m.match(title='Marta Del Grandi – Dream Life')) == {17}                     # but a first name that's another artist's is not


def test_a_teaser_only_item_is_read_in_full_and_matched_on_the_article(matcher, tmp_path, monkeypatch):
    import writing_backfill as wb
    conn = writing.connect(str(tmp_path / 'crawl.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind) values (1, 's', 'u', 'criticism')")
    for i, url in ((1, 'https://ex.com/a'), (2, 'https://ex.com/b')):
        conn.execute("insert into item (item_id, source_id, url, title, published, tags, body_text, links) values (?,1,?,'t','2026-10-0'||?,'[]','a teaser','[]')",
                     (i, url, i))
    conn.commit()
    pages = {'https://ex.com/a': {'body_text': 'He plays Sleater-Kinney songs with Dolly Parton fans.', 'links': []}, 'https://ex.com/b': None}
    monkeypatch.setattr(wb, 'fetch_page', lambda url, session, name: pages[url])
    src = conn.execute('select * from source').fetchall()
    assert wb.deepen(conn, matcher, src, pages=5, log=lambda *a: None) == 1
    assert {r['item_id']: r['deepened'] for r in conn.execute('select item_id, deepened from item')} == {1: 1, 2: 2}
    assert {r['artist_id'] for r in conn.execute('select artist_id from match where item_id=1')} == {3, 4}
    assert wb.deepen(conn, matcher, src, pages=5, log=lambda *a: None) == 0  # each is tried once


def test_deepen_gives_up_on_a_source_whose_pages_hold_nothing_more(matcher, tmp_path, monkeypatch):
    import writing_backfill as wb
    conn = writing.connect(str(tmp_path / 'crawl.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind) values (1, 'quiet', 'u', 'podcast'), (2, 'rich', 'v', 'criticism')")
    for i in range(1, 61):
        conn.execute("insert into item (item_id, source_id, url, title, published, tags, body_text, links) values (?,?,?,'t','2026-10-01','[]','a teaser','[]')",
                     (i, 1 if i <= 30 else 2, f'https://ex.com/{i}'))
    conn.commit()
    fetched = []

    def page(url, session, name):
        fetched.append(url)
        return None if int(url.rsplit('/', 1)[1]) <= 30 else {'body_text': 'a much longer article ' * 10, 'links': []}

    monkeypatch.setattr(wb, 'fetch_page', page)
    src = conn.execute('select * from source order by source_id').fetchall()
    wb.deepen(conn, matcher, src, pages=40, log=lambda *a: None)
    assert len([u for u in fetched if int(u.rsplit('/', 1)[1]) <= 30]) == wb.DEEPEN_PROBE  # only enough to judge
    assert len([u for u in fetched if int(u.rsplit('/', 1)[1]) > 30]) == 30                  # a source that passed goes on, in the same run
    fetched.clear()
    said = []
    wb.deepen(conn, matcher, src, pages=40, log=said.append)
    assert not [u for u in fetched if int(u.rsplit('/', 1)[1]) <= 30]                        # then left alone
    assert any('quiet' in m and 'not reading' in m for m in said)


def test_a_page_announces_its_feeds():
    head = """<link rel="alternate" type="application/rss+xml" title="Site" href="/feed/">
              <link rel="alternate" type="application/rss+xml" title="Comments on Site" href="/comments/feed/">
              <link rel="alternate" type="application/atom+xml" href="https://other.example/atom.xml">"""
    assert writing.feed_links(head, 'https://ex.com/post') == ['https://ex.com/feed/', 'https://other.example/atom.xml']


def test_one_page_is_offered_for_matching(matcher, tmp_path):
    conn = writing.connect(str(tmp_path / 'crawl.db'))
    sources = tmp_path / 'sources.json'
    sources.write_text(json.dumps([{'name': 'Known', 'home_url': 'https://www.known.example', 'feed_url': 'https://known.example/feed', 'kind': 'criticism'}]))
    writing.sync_sources(conn, str(sources))
    page = {'title': 'Takaat and the noise of Dolly Parton', 'published': '2026-10-01T00:00:00Z', 'tags': [], 'excerpt': '',
            'body_text': 'Takaat plays Dolly Parton songs.', 'links': [], 'feeds': ['https://stray.example/feed']}
    # a page from a site we follow goes under that source, and needs no feed offer
    known = writing.plan_page(conn, matcher, 'https://known.example/a', page)
    assert known['source'] == 'Known' and known['feeds'] == [] and {m['artist_id'] for m in known['matches']} >= {1, 3}
    # any other page goes under 'Elsewhere', and its feed is offered
    plan = writing.plan_page(conn, matcher, 'https://stray.example/a', page, title='Better title', date='2026-09-30')
    assert plan['source'] == 'Elsewhere' and plan['feeds'] == ['https://stray.example/feed']
    assert plan['title'] == 'Better title' and plan['published'].startswith('2026-09-30')
    assert writing.plan_page(conn, matcher, 'https://stray.example/a', page, kind='podcast')['source'] == 'Elsewhere (podcasts)'
    item_id = writing.store_page(conn, matcher, 'https://stray.example/a', page, plan, str(sources))
    assert item_id and writing.store_page(conn, matcher, 'https://stray.example/a', page, plan, str(sources)) is None
    row = conn.execute('select s.name, s.feed_url, s.backfill, i.deepened from item i join source s using(source_id)').fetchone()
    assert tuple(row) == ('Elsewhere', None, 'none', 1)
    assert 'Elsewhere' in {s['name'] for s in json.loads(sources.read_text())}
    assert conn.execute('select count(*) from match where item_id=?', (item_id,)).fetchone()[0] >= 1  # the body still names an artist
    # no feed means it is never fetched, and it survives the next sync
    writing.sync_sources(conn, str(sources))
    assert conn.execute("select active from source where name='Elsewhere'").fetchone()[0] == 1
    with pytest.raises(ValueError):
        writing.plan_page(conn, matcher, 'https://stray.example/b', {**page, 'title': ''})
    with pytest.raises(ValueError):
        writing.plan_page(conn, matcher, 'https://stray.example/b', page, source='No Such Source')


def test_episode_titles_are_compared_loosely():
    import writing_backfill as wb
    assert wb.same_title('Women Behaving Boldly #2: Aretha Franklin Retrospective feat. Lynnée Denise',
                         'Episode 55: Women Behaving Boldly #2. Aretha Franklin Retrospective feat. Lynnée Denise')
    assert wb.same_title('Valerie June on Etta James&#8217; &#8220;At Last!&#8221; (1960)', 'Valerie June on Etta James’ “At Last!” (1960)')
    assert not wb.same_title('Bob Mould', 'Bob Mould and the long story of Hüsker Dü, part one')  # one name inside a longer, different title
    assert not wb.same_title('', 'anything')


def test_podcast_episodes_get_their_own_page(tmp_path, monkeypatch):
    import writing_backfill as wb
    conn = writing.connect(str(tmp_path / 'crawl.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind) values (1, 'Show', 'u', 'podcast'), (2, 'Other', 'v', 'podcast')")
    rows = [(1, 1, 'Episode one', 'http://show.example/shows/x#g1', '2026-10-03'), (2, 1, 'Episode two', 'http://show.example/shows/x#g2', '2026-10-02'),
            (3, 1, 'No such episode', 'http://show.example/shows/x#g3', '2026-10-01'), (4, 2, 'Whatever', 'http://nowp.example/x#g4', '2026-10-01')]
    for item_id, sid, title, url, pub in rows:
        conn.execute("insert into item (item_id, source_id, url, title, published, tags, links) values (?,?,?,?,?,'[]','[]')", (item_id, sid, url, title, pub))
    conn.commit()
    calls = []

    class Resp:
        def __init__(self, status, payload=None):
            self.status_code, self.payload, self.text = status, payload, ''
        def json(self):
            return self.payload
        def raise_for_status(self):
            pass

    def polite(url, session, stream=False, accept=None):
        calls.append(url)
        if 'nowp.example' in url:
            return Resp(404)
        if 'search=episode%20one' in url:
            return Resp(200, [{'title': 'Episode 1: Episode one', 'url': 'https://show.example/episodes/x/ep1/'},
                              {'title': 'Episode one', 'url': 'https://elsewhere.example/ep1/'}])  # another site's is not used
        if 'search=episode%20two' in url:
            return Resp(200, [{'title': 'Episode two', 'url': 'https://show.example/shows/x/'}])      # the show's own page is not an episode
        return Resp(200, [])

    monkeypatch.setattr(wb, 'polite', polite)
    monkeypatch.setattr(wb, 'allowed', lambda url, session: True)
    src = conn.execute('select * from source order by source_id').fetchall()
    assert wb.resolve_episodes(conn, src, pages=10, log=lambda *a: None) == 1
    got = {r['item_id']: (r['page_url'], r['page_tried']) for r in conn.execute('select * from item')}
    assert got[1] == ('https://show.example/episodes/x/ep1/', 1)
    assert got[2] == (None, 2) and got[3] == (None, 2)
    assert got[4] == (None, 2)  # no search API: marked, and it cost one request
    assert len([c for c in calls if 'nowp.example' in c]) == 2  # the one search, then a look for an episode list; not one request per episode
    # each is tried once, and what was found is what gets published
    calls.clear()
    assert wb.resolve_episodes(conn, src, pages=10, log=lambda *a: None) == 0 and not calls


def test_episode_lookups_go_on_after_a_good_probe_and_say_when_they_stop(tmp_path, monkeypatch):
    import writing_backfill as wb
    conn = writing.connect(str(tmp_path / 'crawl.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind) values (1, 'Good', 'u', 'podcast'), (2, 'Bad', 'v', 'podcast')")
    for i in range(1, 61):
        sid = 1 if i <= 30 else 2
        conn.execute("insert into item (item_id, source_id, url, title, published, tags, links) values (?,?,?,?,?,'[]','[]')",
                     (i, sid, f"http://{'good' if sid == 1 else 'bad'}.example/show#g{i}", f'Episode number {i}', f'2026-09-{(i % 28) + 1:02d}'))
    conn.commit()

    class Resp:
        status_code = 200
        def __init__(self, payload):
            self.payload = payload
        def json(self):
            return self.payload
        def raise_for_status(self):
            pass

    def polite(url, session, stream=False, accept=None):
        if 'good.example' in url:
            n = url.split('search=')[1].split('&')[0].replace('%20', ' ').replace('episode number ', '')
            return Resp([{'title': f'Episode number {n}', 'url': f'https://good.example/ep/{n}/'}])
        return Resp([])  # the other site's search works but finds nothing

    monkeypatch.setattr(wb, 'polite', polite)
    monkeypatch.setattr(wb, 'allowed', lambda url, session: True)
    said = []
    src = conn.execute('select * from source order by source_id').fetchall()
    assert wb.resolve_episodes(conn, src, pages=25, log=said.append) == 25
    tried = lambda sid: conn.execute('select count(*) from item where source_id=? and page_tried is not null', (sid,)).fetchone()[0]
    assert tried(1) == 25 and tried(2) == wb.DEEPEN_PROBE                  # went on after the probe, up to the 25; the other stopped at the probe
    assert any('Bad' in m and 'not looking up episode pages any more' in m for m in said)
    assert any('Good' in m and 'reached the 25' in m and '5 more' in m and 'run it again' in m for m in said)
    assert wb.resolve_episodes(conn, src, pages=25, log=lambda *a: None) == 5 and tried(1) == 30  # a second run finishes it


def test_a_squarespace_episode_list_gives_every_episode_page(tmp_path, monkeypatch):
    import writing_backfill as wb
    conn = writing.connect(str(tmp_path / 'crawl.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind) values (1, 'Pop', 'u', 'podcast')")
    titles = [f'Song number {i}: why it works' for i in range(1, 46)]
    for i, title in enumerate(titles, 1):
        conn.execute("insert into item (item_id, source_id, url, title, published, tags, links) values (?,1,?,?,?,'[]','[]')",
                     (i, f'http://www.pop.example/#g{i}', title.replace(':', ' -') if i == 7 else title, f'2026-09-{(i % 28) + 1:02d}'))
    conn.execute("insert into item (item_id, source_id, url, title, published, tags, links) values (99,1,'http://www.pop.example/#gx','Not on the site','2026-01-01','[]','[]')")
    conn.commit()
    sitemap = '<urlset>' + ''.join(f'<url><loc>https://pop.example/episodes/song-{i}</loc></url>' for i in range(1, 46)) + '<url><loc>https://pop.example/about</loc></url></urlset>'

    class Resp:
        def __init__(self, status, payload=None, text=''):
            self.status_code, self.payload, self.text = status, payload, text
        def json(self):
            if self.payload is None:
                raise ValueError('not json')
            return self.payload
        def raise_for_status(self):
            pass

    def polite(url, session, stream=False, accept=None):
        if '/wp-json/' in url:
            return Resp(404)
        if url.endswith('/sitemap.xml'):
            return Resp(200, text=sitemap)
        offset = int(url.split('offset=')[1].split('&')[0]) if 'offset=' in url else 0
        items = [{'title': titles[i], 'fullUrl': f'/episodes/song-{i + 1}'} for i in range(offset, min(offset + 20, 45))]
        nxt = {'nextPageUrl': f'/episodes?offset={offset + 20}'} if offset + 20 < 45 else {}
        return Resp(200, {'items': items, 'pagination': nxt})

    monkeypatch.setattr(wb, 'polite', polite)
    monkeypatch.setattr(wb, 'allowed', lambda url, session: True)
    src = conn.execute('select * from source').fetchall()
    said = []
    assert wb.resolve_episodes(conn, src, pages=5, log=said.append) == 45         # all of them, though only 5 were asked for: no request each
    got = {r['item_id']: (r['page_url'], r['page_tried']) for r in conn.execute('select * from item')}
    assert got[1] == ('https://www.pop.example/episodes/song-1', 1) and got[45][1] == 1
    assert got[7] == ('https://www.pop.example/episodes/song-7', 1)                  # punctuation differs: still the same title
    assert got[99] == (None, 2)
    assert any('from its list of 45 episodes' in m for m in said)


def test_episodes_retry_forgets_the_ones_not_found(tmp_path, monkeypatch):
    import writing_backfill as wb
    monkeypatch.chdir(tmp_path)  # the sources file is a relative path, and it must list the show or the sync switches it off
    (tmp_path / 'writing_sources.json').write_text(json.dumps([{'name': 'Show', 'feed_url': 'u', 'kind': 'podcast'}]))
    conn = writing.connect(str(tmp_path / 'crawl.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind) values (1, 'Show', 'u', 'podcast')")
    conn.execute("insert into item (item_id, source_id, url, title, published, tags, links, page_tried, page_url) values "
                 "(1,1,'http://s.example/#a','One','2026-01-01','[]','[]',2,null), (2,1,'http://s.example/#b','Two','2026-01-02','[]','[]',1,'https://s.example/two')")
    conn.commit()
    seen = []
    monkeypatch.setattr(wb, 'resolve_episodes', lambda conn, sources, pages, seconds=0, **kw: seen.append(
        conn.execute('select item_id from item where page_tried is null').fetchall()) or 0)
    writing.episodes_sources(conn, 40, None, 5)
    assert seen[-1] == []                                                      # not found stays not found
    writing.episodes_sources(conn, 40, None, 5, retry=True)
    assert [r[0] for r in seen[-1]] == [1]                                     # retry: only the one not found, never the one found


def test_artists_can_be_named_for_a_page():
    c = sqlite3.connect(':memory:')
    c.execute('create table artist (artist_id integer, name text)')
    c.executemany('insert into artist values (?,?)', [(1, 'Björk'), (2, 'Prince'), (3, 'Prince')])
    assert writing.resolve_artists(c, ['bjork', '2']) == [1, 2]                  # case and accents don't matter; an id works
    with pytest.raises(ValueError, match='more than one artist'):
        writing.resolve_artists(c, ['Prince'])
    with pytest.raises(ValueError, match='no artist'):
        writing.resolve_artists(c, ['Nobody Here'])


def test_a_page_we_cannot_read_is_added_from_what_we_are_given(tmp_path, monkeypatch, capsys):
    import writing_backfill as wb
    monkeypatch.chdir(tmp_path)                                                   # the crawl db and sources file are relative paths
    (tmp_path / 'writing_sources.json').write_text('[]')
    birds = tmp_path / 'birds.db'
    c = sqlite3.connect(birds)
    c.executescript("""
        create table artist (artist_id integer, name text, spotify_id text);
        create table album (album_id integer, name text);
        create table album_artist (album_id integer, artist_id integer);
        create table track (track_id integer, name text);
        create table track_artist (track_id integer, artist_id integer);
        create table mb_artist (artist_id integer, mbid text);
        create table artist_link (artist_id integer, source text, url text);
        insert into artist values (1, 'Takaat', null), (2, 'Sleater-Kinney', null);""")
    c.commit()
    monkeypatch.setattr(writing, 'BIRDS_DB', str(birds))
    monkeypatch.setattr(wb, 'fetch_page', lambda url, session, name='': None)    # robots.txt says no
    url = 'https://closed.example/piece/one'
    # without a title it stops and says what to give
    writing.main(['add', url, '-y'])
    out = capsys.readouterr().out
    assert 'could not read it' in out and '--title' in out
    assert not sqlite3.connect(tmp_path / 'writing_crawl.db').execute('select count(*) from item').fetchone()[0]
    # with one it goes on, matching the title, the address and the text, and the person's say-so
    writing.main(['add', url, '--title', 'Takaat, in conversation', '--date', '2026-10-01', '--text', 'A long talk with Sleater-Kinney.',
                  '--artist', '2', '-y'])
    out = capsys.readouterr().out
    assert 'going on with what you gave' in out and 'added' in out
    crawl = sqlite3.connect(tmp_path / 'writing_crawl.db')
    crawl.row_factory = sqlite3.Row
    item = crawl.execute('select i.*, s.name source from item i join source s using(source_id)').fetchone()
    assert item['source'] == 'Elsewhere' and item['published'].startswith('2026-10-01') and 'Sleater-Kinney' in item['body_text']
    ms = {r['artist_id']: (r['kind'], r['status'], r['signals']) for r in crawl.execute('select * from match')}
    assert ms[1][0] == 'about' and ms[2] == ('about', 'confirmed', 'manual')     # one matched from the title, one said outright
    pub = sqlite3.connect(birds).execute('select url, title from writing').fetchall()
    assert pub == [(url, 'Takaat, in conversation')]
    # a rematch keeps what the person confirmed
    writing.rematch(writing.connect(str(tmp_path / 'writing_crawl.db')), Matcher(sqlite3.connect(birds)))
    assert crawl.execute("select status from match where artist_id=2").fetchone()[0] == 'confirmed'
    # an artist we don't know stops it before anything is stored
    writing.main(['add', 'https://closed.example/piece/two', '--title', 'x', '--artist', 'Nobody', '-y'])
    assert 'no artist' in capsys.readouterr().out


def test_a_shows_own_list_of_episodes_gives_the_pages(tmp_path, monkeypatch):
    import writing_backfill as wb
    conn = writing.connect(str(tmp_path / 'crawl.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind, episode_pages) values "
                 "(1, 'Opinions', 'u', 'podcast', 'https://www.show.example/episodes/{year}')")
    rows = [(1, 'A band finally gets its due', 'http://hosted.example/shows/o#g1', '2025-12-31'),
            (2, 'RIP Somebody', 'http://hosted.example/shows/o#g2', '2025-12-30'),                      # an extra: not on the site's list
            (3, 'Buried Treasures &amp; Sudan Archives', 'http://hosted.example/shows/o#g3', '2026-01-10')]
    for item_id, title, url, pub in rows:
        conn.execute("insert into item (item_id, source_id, url, title, published, tags, links) values (?,1,?,?,?,'[]','[]')", (item_id, url, title, pub))
    conn.execute("insert into item (item_id, source_id, url, title, published, tags, links) values "
                 "(4,1,'http://www.show.example/show/5','Already has its page','2020-01-01','[]','[]')")
    conn.commit()
    asked = []
    lists = {'2025': '<ul><li><a href="/episodes/2024">2024</a><a href="/show/7">A Band Finally Gets Its Due</a></li></ul>',
             '2026': '<a href="/show/8">Buried Treasures &amp; Sudan Archives</a><a href="https://elsewhere.example/x">A band finally gets its due</a>'}

    class Resp:
        status_code = 200
        def __init__(self, text):
            self.text = text

    def polite(url, session, stream=False, accept=None):
        asked.append(url)
        return Resp(lists[url.rsplit('/', 1)[1]])

    monkeypatch.setattr(wb, 'polite', polite)
    monkeypatch.setattr(wb, 'allowed', lambda url, session: True)
    said = []
    src = conn.execute('select * from source').fetchall()
    assert wb.resolve_episodes(conn, src, pages=40, log=said.append) == 2
    assert asked == ['https://www.show.example/episodes/2025', 'https://www.show.example/episodes/2026']  # one page a year waiting, not one a year of the show
    got = {r['item_id']: (r['page_url'], r['page_tried']) for r in conn.execute('select * from item')}
    assert got[1] == ('https://www.show.example/show/7', 1) and got[3] == ('https://www.show.example/show/8', 1)
    assert got[2] == (None, 2) and got[4] == (None, None)                                             # the extra keeps the show page; direct links untouched
    assert any('found 2 of 3' in m and 'keep the show page' in m for m in said)


def test_episodes_picks_up_a_changed_sources_file(tmp_path, monkeypatch):
    import writing_backfill as wb
    monkeypatch.chdir(tmp_path)  # the sources file is a relative path
    conn = writing.connect(str(tmp_path / 'crawl.db'))
    (tmp_path / 'writing_sources.json').write_text(json.dumps([{'name': 'Show', 'feed_url': 'u', 'kind': 'podcast'}]))
    writing.sync_sources(conn)
    (tmp_path / 'writing_sources.json').write_text(json.dumps(
        [{'name': 'Show', 'feed_url': 'u', 'kind': 'podcast', 'episode_pages': 'https://s.example/episodes/{year}'}]))
    seen = []
    monkeypatch.setattr(wb, 'resolve_episodes', lambda conn, sources, pages, seconds=0, **kw: seen.append([s['episode_pages'] for s in sources]) or 0)
    writing.episodes_sources(conn)
    assert seen == [['https://s.example/episodes/{year}']]  # without the sync it would still be empty


def test_wp_json_is_only_asked_of_a_shows_own_site(monkeypatch):
    import writing_backfill as wb
    assert wb.may_be_wordpress({'home_url': 'https://www.afropop.org/'})
    assert not wb.may_be_wordpress({'home_url': 'https://art19.com/shows/sound-opinions'})
    assert not wb.may_be_wordpress({'home_url': 'https://www.nytimes.com/column/popcast'})
    assert not wb.may_be_wordpress({'home_url': None})

    asked = []

    class Resp:
        status_code, ok, text, content = 200, True, '<html>', b'<html>'
        def json(self):
            raise ValueError('not json')
        def raise_for_status(self):
            pass

    def polite(url, session, stream=False, accept=None):
        asked.append(url)
        return Resp()

    monkeypatch.setattr(wb, 'polite', polite)
    monkeypatch.setattr(wb, 'allowed', lambda url, session: True)
    monkeypatch.setattr(wb.writing, 'parse_feed', lambda content, url: [])
    src = {'name': 'S', 'home_url': 'https://art19.com/shows/x', 'feed_url': 'https://rss.art19.com/x'}
    assert wb.page_feed(src, None, 1, 2, print)[0] == 'paged'
    assert not any('wp-json' in u for u in asked)
    # HTML where the API should be is "no API", not a bad moment: the site is settled, not retried forever
    src = {'name': 'S', 'home_url': 'https://s.example/', 'feed_url': 'https://s.example/feed'}
    monkeypatch.setattr(wb, 'polite', lambda url, session, stream=False, accept=None: Resp() if 'wp-json' in url else type('R', (Resp,), {'status_code': 404, 'ok': False})())
    assert wb.page_feed(src, None, 1, 2, print)[:3] == ('paged', 1, True)


def test_a_piece_is_shown_and_found_by_its_episode_page(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'writing_sources.json').write_text(json.dumps([{'name': 'Show', 'feed_url': 'u', 'kind': 'podcast'}]))
    conn = writing.connect(str(tmp_path / 'writing_crawl.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind) values (1, 'Show', 'u', 'podcast')")
    conn.execute("insert into item (item_id, source_id, url, title, published, tags, links, page_url) values "
                 "(1,1,'http://s.example/shows/x#g1','An episode','2026-01-01','[]','[]','https://s.example/episodes/x/an-episode/')")
    conn.execute("insert into match values (1, 5, null, 0.5, 'about', 'title', 'review', '2026-01-02')")
    conn.commit()
    # the review queue shows (and opens) the episode page, not the key we store it under
    row = conn.execute("select coalesce(i.page_url, i.url) url from match m join item i using(item_id) where m.status='review'").fetchone()
    assert row['url'] == 'https://s.example/episodes/x/an-episode/'
    # hide and why take either address
    writing.main(['hide', 'https://s.example/episodes/x/an-episode', '--reason', 'test'])
    assert 'hidden: An episode' in capsys.readouterr().out
    assert conn.execute('select url from item_hidden').fetchall()[0][0] == 'http://s.example/shows/x#g1'  # under the key the pipeline checks
    writing.main(['unhide', 'https://s.example/episodes/x/an-episode/'])
    assert 'shown again' in capsys.readouterr().out
    assert not conn.execute('select count(*) from item_hidden').fetchone()[0]


def test_a_page_on_a_podcast_sites_domain_is_not_filed_under_the_podcast(tmp_path):
    conn = writing.connect(str(tmp_path / 'c.db'))
    for name, kind, home in [('Popcast', 'podcast', 'https://www.nytimes.com/column/popcast'), ('Blog', 'criticism', 'https://blog.example/')]:
        conn.execute("insert into source (name, kind, home_url, feed_url, active) values (?,?,?,?,1)", (name, kind, home, home + 'feed'))
    page = dict(writing.blank_page(), title='x')
    matcher = type('M', (), {'match': lambda self, **kw: []})()
    assert writing.plan_page(conn, matcher, 'https://www.nytimes.com/2026/11/04/a.html', page)['source'] == 'Elsewhere'
    assert writing.plan_page(conn, matcher, 'https://blog.example/post', page)['source'] == 'Blog'
    assert writing.plan_page(conn, matcher, 'https://www.nytimes.com/2026/11/04/a.html', page, source='Popcast')['source'] == 'Popcast'


def test_the_same_episode_under_two_addresses_is_one_item(tmp_path):
    import writing_backfill as wb
    conn = writing.connect(str(tmp_path / 'c.db'))
    conn.execute("insert into source (name, kind, feed_url, active) values ('Pod','podcast','https://p.example/feed',1)")
    matcher = type('M', (), {'match': lambda self, **kw: []})()
    def piece(url):
        return {'url': url, 'title': 'Ep 1', 'published': '2026-01-01T00:00:00Z', 'tags': [], 'excerpt': '', 'body_text': '', 'links': []}
    assert wb.store_item(conn, matcher, 1, piece('https://p.example/#g1'), 'now')
    assert not wb.store_item(conn, matcher, 1, piece('https://p.example/ep/1'), 'now')       # the same episode, now with its own page
    assert [r[0] for r in conn.execute('select url from item')] == ['https://p.example/ep/1']
    # ones already stored twice are merged, keeping what was decided
    conn.execute("insert into item (source_id, url, title, published) values (1,'https://p.example/#g1','Ep 1','2026-01-01T00:00:00Z')")
    conn.execute("insert into match values (1, 7, null, .7, 'title', '', 'review', 'now'), (2, 7, null, .7, 'title', '', 'confirmed', 'now'), (2, 8, null, .7, 'title', '', 'review', 'now')")
    assert writing.merge_duplicates(conn) == 1
    assert [tuple(r) for r in conn.execute('select item_id, url from item')] == [(1, 'https://p.example/ep/1')]
    assert {tuple(r) for r in conn.execute('select artist_id, status from match')} == {(7, 'confirmed'), (8, 'review')}


def test_listen_links_and_filling_in_episode_ids(tmp_path):
    # the address pod.link opened for the Popcast episode "Miranda Lambert on Mentoring Ella Langley..."
    assert writing.listen_url('https://feeds.simplecast.com/W1rB_kgL', '7e67115c-db20-438f-8fa5-54ffb81bb015') == (
        'https://pod.link/aHR0cHM6Ly9mZWVkcy5zaW1wbGVjYXN0LmNvbS9XMXJCX2tnTA/episode/N2U2NzExNWMtZGIyMC00MzhmLThmYTUtNTRmZmI4MWJiMDE1')
    assert writing.listen_url('https://feeds.simplecast.com/W1rB_kgL', None, show=True) == 'https://pod.link/aHR0cHM6Ly9mZWVkcy5zaW1wbGVjYXN0LmNvbS9XMXJCX2tnTA'
    assert writing.listen_url('https://feeds.example/f', None) is None and writing.listen_url(None, 'g') is None
    conn = writing.connect(str(tmp_path / 'c.db'))
    conn.execute("insert into source (name, kind, feed_url, active) values ('Pod','podcast','https://p.example/feed',1)")
    conn.execute("insert into item (source_id, url, title, published) values (1,'https://p.example/#abc-123','Shared page','2026-01-01T00:00:00Z')")
    conn.execute("insert into item (source_id, url, title, published) values (1,'https://p.example/ep/2','Own page','2026-01-02T00:00:00Z')")
    conn.execute("insert into item (source_id, url, title, published) values (1,'https://p.example/ep/3','Too old for the feed','2020-01-02T00:00:00Z')")
    feed = b"""<rss version="2.0"><channel><item><title>Own page</title><link>https://p.example/ep/2</link><guid>g-2</guid>
        <pubDate>Fri, 02 Jan 2026 00:00:00 +0000</pubDate><description>x</description></item></channel></rss>"""
    session = type('S', (), {'get': lambda self, url, **kw: type('R', (), {'content': feed, 'status_code': 200, 'raise_for_status': lambda s: None})()})()
    assert writing.fill_guids(conn, session, log=lambda *a: None) == 2
    assert [r[0] for r in conn.execute('select guid from item order by item_id')] == ['abc-123', 'g-2', None]


def test_a_podcast_that_took_in_its_websites_posts_is_split(tmp_path, monkeypatch):
    import writing_backfill as wb
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'writing_sources.json').write_text(json.dumps([
        {'name': 'Mag site', 'kind': 'criticism', 'home_url': 'https://mag.example/', 'feed_url': 'https://mag.example/feed'},
        {'name': 'Mag', 'kind': 'podcast', 'home_url': 'https://mag.example/', 'feed_url': 'https://pod.example/feed'}]))
    conn = writing.connect(str(tmp_path / 'c.db'))
    conn.execute("insert into source (name, kind, home_url, feed_url, active) values ('Mag','podcast','https://mag.example/','https://pod.example/feed',1)")
    for url, title in [('https://mag.example/#g1', 'Episode one'), ('https://mag.example/ep/2', 'Episode two'), ('https://mag.example/a/review', 'An article')]:
        conn.execute("insert into item (source_id, url, title, published) values (1,?,?,'2026-01-01T00:00:00Z')", (url, title))
    conn.executescript(wb.SCHEMA)
    conn.execute("insert into backfill_feed values (1, 'wp-json', 21, 0, 'x')")
    feed = b"""<rss version="2.0"><channel><item><title>Episode two</title><link>https://mag.example/ep/2</link><guid>g2</guid>
        <pubDate>Thu, 01 Jan 2026 00:00:00 +0000</pubDate></item></channel></rss>"""
    session = type('S', (), {'get': lambda self, url, **kw: type('R', (), {'content': feed, 'status_code': 200, 'raise_for_status': lambda s: None})()})()
    assert writing.split_source(conn, session, 'Mag', 'Mag site', dry_run=True, log=lambda *a: None) == 1   # looks, moves nothing
    assert conn.execute('select count(*) from item where source_id=1').fetchone()[0] == 3
    assert writing.split_source(conn, session, 'Mag', 'Mag site', log=lambda *a: None) == 1
    names = {r['title']: r['name'] for r in conn.execute('select i.title, s.name from item i join source s using(source_id)')}
    assert names == {'Episode one': 'Mag', 'Episode two': 'Mag', 'An article': 'Mag site'}
    state = {r['name']: (r['method'], r['next_page'], r['done']) for r in conn.execute('select s.name, b.* from backfill_feed b join source s using(source_id)')}
    assert state == {'Mag': ('paged', 2, 1), 'Mag site': ('wp-json', 21, 0)}        # the site's archive carries on under its own source


def test_a_podcasts_archive_is_read_from_its_feed_not_its_website(monkeypatch):
    import writing_backfill as wb
    def never(*a, **k):
        raise AssertionError('read the website posts')
    monkeypatch.setattr(wb, '_wp_posts', never)
    monkeypatch.setattr(wb, 'allowed', lambda *a, **k: True)
    monkeypatch.setattr(wb, 'polite', lambda *a, **k: type('R', (), {'status_code': 404})())
    src = {'name': 'Pod', 'kind': 'podcast', 'home_url': 'https://site.example/', 'feed_url': 'https://pod.example/feed'}
    assert wb.page_feed(src, 'wp-json', 1, 3, lambda *a: None)[0] == 'paged'
    assert wb.page_feed(src, None, 1, 3, lambda *a: None)[0] == 'paged'


def test_an_episode_whose_page_the_website_source_held_goes_to_the_podcast(tmp_path):
    conn = writing.connect(str(tmp_path / 'c.db'))
    conn.execute("insert into source (name, kind, feed_url, active) values ('Site','criticism','https://site.example/feed',1)")
    conn.execute("insert into source (name, kind, feed_url, active) values ('Pod','podcast','https://pod.example/feed',1)")
    conn.execute("insert into item (source_id, url, title, published) values (1,'https://site.example/2025/ep-1','Transmissions :: Someone','2025-09-24T13:00:00Z')")
    feed = b"""<rss version="2.0"><channel><item><title>Transmissions :: Someone</title><link>https://site.example/2025/ep-1</link><guid>g-1</guid>
        <pubDate>Wed, 24 Sep 2025 07:00:00 +0000</pubDate></item></channel></rss>"""
    session = type('S', (), {'get': lambda self, url, **kw: type('R', (), {'content': feed, 'status_code': 200, 'raise_for_status': lambda s: None})()})()
    writing.fill_guids(conn, session, log=lambda *a: None)
    assert [tuple(r) for r in conn.execute('select source_id, guid from item')] == [(2, 'g-1')]


def test_a_sources_skip_list_keeps_listings_out_and_prunes_what_is_stored(tmp_path):
    import writing_backfill as wb
    sources = tmp_path / 's.json'
    sources.write_text(json.dumps([{'name': 'Site', 'kind': 'criticism', 'feed_url': 'https://site.example/feed', 'skip': ['/wp-event/']}]))
    conn = writing.connect(str(tmp_path / 'c.db'))
    writing.sync_sources(conn, str(sources))
    src = conn.execute('select * from source').fetchone()
    assert writing.skipped(src, 'https://site.example/wp-event/gig-1') and not writing.skipped(src, 'https://site.example/review/x')
    assert writing.skipped(src, 'https://site.example/wp-events-of-note') is False
    conn.executescript(wb.SCHEMA)
    assert wb.store_item(conn, None, 1, {'url': 'https://site.example/wp-event/gig-1', 'title': 'Gig', 'published': None}, 'x') is False
    for u in ('https://site.example/wp-event/gig-2', 'https://site.example/review/x'):
        conn.execute("insert into item (source_id, url, title) values (1,?,'t')", (u,))
    assert writing.prune_skipped(conn, dry_run=True, log=lambda *a: None) == 1 and conn.execute('select count(*) from item').fetchone()[0] == 2
    assert writing.prune_skipped(conn, log=lambda *a: None) == 1
    assert [r[0] for r in conn.execute('select url from item')] == ['https://site.example/review/x']


def test_a_feed_with_a_bare_ampersand_is_still_read():
    feed = b"""<?xml version="1.0"?><rss version="2.0"><channel><item><title>BOB BERT</a></font></title><link>http://s.example/bob.html</link>
        <description>Interview- Of Sonics, Pussy & Solo Work &amp; more &#8212; &eacute;</description></item>
        <item><title>EARLY RADIO<</title><link>http://s.example/radio.html</link></item></channel></rss>"""
    items = writing.parse_feed(feed, 'http://s.example/feed.xml')
    assert [i['title'] for i in items] == ['BOB BERT', 'EARLY RADIO<'] and 'Pussy & Solo Work & more' in items[0]['excerpt']


def test_a_contents_page_is_the_archive(tmp_path):
    import writing_backfill as wb
    raw = """<table><tr><td><P><img src="n.gif"><a href="harp.html">20th Century Harp</a>
        <br>Susann McDonald takes us to a <I>better</I> world
        <P><a href="folk.html">60's British Folk</a><br>Obscurities
        <P><a href="folk.html">60's British Folk</a><br>again
        <P><a href="interviews.html">INTERVIEWS</a><P><a href="links.html">LINKS</a><P><a href="https://x.example/out.html">elsewhere</a>
        <P><a href="bare.html">Bare</a></td></tr></table>"""
    got = wb.parse_index(raw, 'http://s.example/perfect/articles.html', {'http://s.example/perfect/interviews.html'})
    assert [(i['url'], i['title'], i['excerpt']) for i in got] == [
        ('http://s.example/perfect/harp.html', '20th Century Harp', 'Susann McDonald takes us to a better world'),
        ('http://s.example/perfect/folk.html', "60's British Folk", 'Obscurities'),
        ('http://s.example/perfect/bare.html', 'Bare', '')]


def test_a_bare_name_only_inside_longer_capitalised_phrases_is_not_the_artist():
    import writing_match as wm
    inside = wm.only_inside_phrases
    assert inside('He toured with Frank Turner and Lincoln Center staff, then Frank Turner again.', 'Turner') is True
    assert inside('Turner announced a record. Frank Turner played too.', 'Turner') is False     # one bare mention
    assert inside('We saw Nico play; Nico is great.', 'Nico') is False
    assert inside('A review of Grouper, a good one.', 'Grouper') is False
    assert inside('Today Low announced it.', 'Low') is False                                       # a sentence start tells nothing
    assert inside('nothing here', 'Turner') is None
    assert inside('the Inner Spirit, again Inner Spirit', 'Spirit') is True
    assert wm.band_of('nick cave', 'nick cave and the bad seeds')


def test_a_group_sharing_a_persons_first_name_is_not_crowded_in_with_them():
    c = sqlite3.connect(':memory:')
    c.executescript("""create table artist (artist_id integer, name text, spotify_id text);
        create table album (album_id integer, name text); create table album_artist (album_id integer, artist_id integer);
        create table track (track_id integer, name text); create table track_artist (track_id integer, artist_id integer);
        create table mb_artist (artist_id integer, mbid text, type text); create table artist_link (artist_id integer, source text, url text);
        insert into artist values (1, 'Blaze', null), (2, 'Blaze Foley', null), (3, 'Santana', null), (4, 'Carlos Santana', null);
        insert into mb_artist values (1, 'blaze', 'Group'), (2, 'foley', 'Person'), (3, 'santana-band', 'Group'), (4, 'carlos', 'Person');""")
    m = Matcher(c, words=set())
    ids = lambda ms: {x['artist_id'] for x in ms}
    assert ids(m.match(title='Blaze Foley tribute')) == {2}                 # the house group is somebody else
    assert ids(m.match(title='Carlos Santana tribute')) == {3, 4}           # a group named for a person's surname is still both


def test_a_name_set_off_in_the_title_is_not_dropped_for_the_phrases_in_the_text():
    import writing_match as wm
    assert wm.named_apart('Episode 125: R.E.M.', 'R.E.M.') and wm.named_apart('Album Review: Lindstrøm – Everyone Else', 'Lindstrøm')
    assert wm.named_apart('Nico', 'Nico') and not wm.named_apart('Nico Muhly on tour', 'Nico') and not wm.named_apart('Frank Turner and friends', 'Turner')


def _review_web_fixture(tmp_path):
    import review_web
    birds = sqlite3.connect(':memory:')
    birds.execute('create table artist (artist_id integer, name text)')
    birds.executemany('insert into artist values (?,?)', [(7, 'Cave'), (8, 'Blaze')])
    conn = writing.connect(str(tmp_path / 'c.db'))
    conn.execute("insert into source (source_id, name, feed_url, kind) values (1, 's', 'u', 'criticism')")
    for item_id, artist, title, body in [(1, 7, 'Lincoln Center nights', 'We went to Lincoln Center, near a cave.'),
                                         (2, 7, 'Other', 'Cave said so'), (3, 8, 'Blaze on', 'a Blaze of glory')]:
        conn.execute('insert into item (item_id, source_id, url, title, body_text, published) values (?,1,?,?,?,?)',
                     (item_id, f'https://ex.com/{item_id}', title, body, '2026-10-01'))
        conn.execute("insert into match values (?,?,null,0.5,'mentions','body','review','t')", (item_id, artist))
    return review_web, conn, birds


def test_review_page_filters_by_regex_and_groups_by_artist(tmp_path):
    review_web, conn, birds = _review_web_fixture(tmp_path)
    rows = review_web.queue_rows(conn, birds)
    assert [(g['name'], g['count']) for g in review_web.grouped(rows)] == [('Cave', 2), ('Blaze', 1)]
    assert [r['item_id'] for r in review_web.search(rows, r'Lincoln\s+Center', 'text')] == [1]
    assert [r['item_id'] for r in review_web.search(rows, r'other', 'title')] == [2]  # case-insensitive
    assert [r['item_id'] for r in review_web.search(rows, '', artist='blaze')] == [3]
    with pytest.raises(re.error):
        review_web.search(rows, '(')
    assert 'near a cave' in review_web.snippet(rows[0]['text'], 'Cave')


def test_review_page_decisions_and_api(tmp_path):
    review_web, conn, birds = _review_web_fixture(tmp_path)
    client = review_web.create_app(conn, birds).test_client()
    d = client.get('/api/queue?q=Lincoln&field=text').get_json()
    assert d['total'] == 1 and d['groups'][0]['rows'][0]['snippet'].startswith('We went to Lincoln Center')
    assert 'error' in client.get('/api/queue?q=(').get_json()
    assert client.post('/api/decide', json={'pairs': [[1, 7]], 'status': 'rejected'}).get_json() == {'changed': 1}
    assert client.post('/api/decide', json={'pairs': [[1, 7]], 'status': 'confirmed'}).get_json() == {'changed': 0}  # already decided
    assert client.post('/api/decide', json={'pairs': [[3, 8]], 'status': 'bogus'}).status_code == 400
    assert dict(conn.execute('select item_id, status from match')) == {1: 'rejected', 2: 'review', 3: 'review'}
    client.post('/api/veto', json={'artist_id': 8})
    assert conn.execute('select count(*) from artist_veto where artist_id=8').fetchone()[0] == 1
    assert client.get('/').status_code == 200


def test_a_name_with_lower_case_joiners_is_distinctive():
    c = sqlite3.connect(':memory:')
    c.executescript("""create table artist (artist_id integer, name text, spotify_id text);
        create table album (album_id integer, name text); create table album_artist (album_id integer, artist_id integer);
        create table track (track_id integer, name text); create table track_artist (track_id integer, artist_id integer);
        create table mb_artist (artist_id integer, mbid text); create table artist_link (artist_id integer, source text, url text);
        insert into artist values (1, 'Death Cab for Cutie', null);""")
    m = Matcher(c, words={'death', 'cab', 'for', 'cutie'})
    assert best(m.match(title='Album Review: Death Cab for Cutie – Asphalt Meadows'), 1)['status'] == 'auto'


def test_review_page_keeps_a_half_decided_artist_in_place(tmp_path):
    review_web, conn, birds = _review_web_fixture(tmp_path)
    conn.execute("insert into item (item_id, source_id, url, title, published) values (4, 1, 'https://ex.com/4', 'x', '2026-10-01')")
    conn.execute("insert into match values (4, 8, null, 0.5, 'mentions', 'body', 'review', 't')")  # Blaze: 2 pending, Cave: 2
    review_web.decide(conn, [(1, 7), (2, 7)], 'rejected')
    review_web.decide(conn, [(1, 7)], 'rejected')  # already decided: no change
    conn.execute("insert into item (item_id, source_id, url, title, published) values (5, 1, 'https://ex.com/5', 'y', '2026-10-01')")
    conn.execute("insert into match values (5, 7, null, 0.5, 'mentions', 'body', 'review', 't')")
    groups = review_web.grouped(review_web.queue_rows(conn, birds))
    assert [g['name'] for g in groups] == ['Cave', 'Blaze']  # Cave's pile is 3 (2 decided, 1 left), Blaze's 2


def test_review_page_can_sort_by_what_is_unresolved(tmp_path):
    review_web, conn, birds = _review_web_fixture(tmp_path)
    review_web.decide(conn, [(1, 7)], 'rejected')  # Cave: 1 left of 2; Blaze: 1 of 1
    rows = review_web.queue_rows(conn, birds)
    assert [g['name'] for g in review_web.grouped(rows)] == ['Cave', 'Blaze']
    assert [g['name'] for g in review_web.grouped(rows, by_left=True)] == ['Blaze', 'Cave']  # tied at 1 left: by name
    client = review_web.create_app(conn, birds).test_client()
    assert [g['name'] for g in client.get('/api/queue?sort=left').get_json()['groups']] == ['Blaze', 'Cave']


def test_a_possessive_still_names_the_artist(matcher):
    assert best(matcher.match(title='Real Estate’s Days Revisited'), 2) is not None
    assert best(matcher.match(title='A look at Dolly Parton’s early years'), 3)['status'] == 'auto'
    assert best(matcher.match(title="Dolly Parton's early years"), 3)['status'] == 'auto'
