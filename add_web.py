"""A local page for adding tracks that aren't on Spotify to a show: `python add_web.py`, then open http://127.0.0.1:5051.

Pick a show, click "＋ add here" between two tracks (or at the end), paste the YouTube link (it fills in the title,
the artist and, with a YOUTUBE_API_KEY, the length), fix whatever's wrong, and save. The track goes into the show at
that spot and counts like any other (see offspotify.py). The page also shows the show's own note, since older shows
said what was missing there ("you'll have to imagine ...").

Local only: it listens on 127.0.0.1, it is a separate Flask app that app.py never imports, and it writes birdnest.db
directly (git is the undo; don't run it while load_playlist.py is). Saved changes reach the site's search index and
analysis cache when you press "Rebuild" (or the page's Done), and the site when you deploy.
"""
import html
import sys
import threading

from flask import Flask, jsonify, request

import finish
import load_djs
import models
import offspotify

app = Flask(__name__)
DB = offspotify.DB_PATH


def db():
    return offspotify.connect(DB)


@app.get('/api/shows')
def api_shows():
    con = db()
    return jsonify([{**s, 'description': html.unescape(s['description'] or '')} for s in offspotify.shows(con)])


@app.get('/api/show/<int:playlist_id>')
def api_show(playlist_id):
    con = db()
    return jsonify({'tracks': offspotify.show_tracks(con, playlist_id), 'djs': offspotify.show_djs(con, playlist_id)})


@app.post('/api/dj')
def api_dj():
    j = request.get_json()
    return _write(lambda con: offspotify.set_dj(con, j['playlist_id'], j['sequence'], j.get('dj_id')))


@app.get('/api/lookup')
def api_lookup():
    return jsonify(offspotify.lookup(request.args.get('url', '')))


@app.get('/api/artists')
def api_artists():
    return jsonify(offspotify.artist_names(db(), request.args.get('q', '')) if request.args.get('q') else [])


def _write(fn):
    con = db()
    try:
        fn(con)
        con.commit()
        return jsonify({'ok': True})
    except ValueError as e:
        con.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 400
    finally:
        con.close()


def _fields(j):
    return (j.get('title'), j.get('artist'), j.get('url') or '', j.get('duration') or '', j.get('album') or '', int(j['dj_id']) if j.get('dj_id') else None)


@app.post('/api/insert')
def api_insert():
    j = request.get_json()
    if j.get('spotify'):  # on Spotify after all (or pasted as a Spotify link): the playlist loader's way
        try:
            offspotify.add_spotify_track(DB, j['playlist_id'], j['position'], j['spotify'], int(j['dj_id']) if j.get('dj_id') else None)
            return jsonify({'ok': True})
        except ValueError as e:
            return jsonify({'ok': False, 'error': str(e)}), 400
        except Exception as e:  # Spotify unreachable or not configured
            return jsonify({'ok': False, 'error': f'Spotify: {e}'}), 502
    return _write(lambda con: offspotify.insert_track(con, j['playlist_id'], j['position'], *_fields(j)))


@app.get('/api/spotify')
def api_spotify():
    try:
        return jsonify({'hits': offspotify.search_spotify(request.args.get('q', ''))})
    except Exception as e:  # not configured (SPOTIPY_CLIENT_ID/SECRET), offline, rate-limited
        return jsonify({'hits': [], 'error': f'{type(e).__name__}: {e}'})


@app.post('/api/show')
def api_new_show():
    f = request.form
    con = db()
    try:
        pid = offspotify.create_show(con, f.get('date'), f.get('note', ''), f.get('credit', ''))
        image = request.files.get('image')
        if image and image.filename:
            offspotify.save_image(f.get('date'), image.filename, image.read())
        con.commit()
    except ValueError as e:
        con.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 400
    finally:
        con.close()
    note = ''
    if f.get('djs', '').strip():
        session = models.get_session(DB, create_all=False)
        ok = load_djs.add(f"{f['date']} {f['djs'].strip()}", commit=True, session=session)
        session.close()
        note = '' if ok else "The show is made, but the DJs line wasn't understood; add them with load_djs.py."
    return jsonify({'ok': True, 'playlist_id': pid, 'note': note})


JOB = {'running': False, 'lines': []}


@app.post('/api/finish')
def api_finish():
    """The post-load jobs for a show, in the background: poll /api/job."""
    if JOB['running']:
        return jsonify({'ok': False, 'error': 'already running'}), 409
    pid = request.get_json()['playlist_id']
    JOB.update(running=True, lines=[])

    def run():
        try:
            finish.finish(DB, pid, log=JOB['lines'].append)
        finally:
            JOB['running'] = False
    threading.Thread(target=run, daemon=True).start()
    return jsonify({'ok': True})


@app.post('/api/rebuild')
def api_rebuild():
    offspotify.rebuild(DB)
    return jsonify({'ok': True})


@app.get('/api/job')
def api_job():
    return jsonify(JOB)


@app.post('/api/edit')
def api_edit():
    j = request.get_json()
    return _write(lambda con: offspotify.edit_track(con, j['playlist_id'], j['sequence'], *_fields(j)))


@app.post('/api/remove')
def api_remove():
    j = request.get_json()
    return _write(lambda con: offspotify.remove_track(con, j['playlist_id'], j['sequence']))


@app.get('/')
def page():
    return PAGE


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Add off-Spotify tracks</title>
<style>
  :root { --bg:#faf8f3; --ink:#1d1b18; --ink2:#6b655c; --line:#ddd6c8; --accent:#b3361e; --off:#fff3d6; }
  @media (prefers-color-scheme: dark) { :root { --bg:#1c1b19; --ink:#ece7dc; --ink2:#9d968a; --line:#3a3731; --accent:#ee8b72; --off:#3a3220; } }
  body { margin:0; font:16px/1.4 system-ui, sans-serif; background:var(--bg); color:var(--ink); }
  main { max-width:900px; margin:0 auto; padding:16px; }
  select, input, button { font:inherit; color:inherit; background:var(--bg); border:1px solid var(--line); border-radius:6px; padding:6px 10px; }
  button { cursor:pointer; } button.primary { background:var(--accent); color:#fff; border-color:var(--accent); }
  button.link { border:0; background:none; color:var(--accent); padding:2px 6px; }
  h1 { font-size:1.3rem; margin:0 0 12px; }
  .bar { display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin-bottom:12px; }
  .note { background:var(--off); border-radius:6px; padding:8px 12px; margin:8px 0 16px; white-space:pre-wrap; }
  .gap { text-align:center; margin:0; height:10px; position:relative; }
  .gap button { position:absolute; left:50%; transform:translate(-50%,-50%); top:50%; font-size:.8rem; padding:0 10px; opacity:.25; }
  .gap:hover button, .gap button:focus, .gap.open button { opacity:1; }
  .row { display:flex; gap:10px; align-items:baseline; padding:6px 10px; border:1px solid var(--line); border-radius:6px; }
  .row.off { background:var(--off); }
  .row .n { width:2.5em; text-align:right; color:var(--ink2); font-variant-numeric:tabular-nums; }
  .row .t { flex:1; } .row .a { color:var(--ink2); } .row .d { color:var(--ink2); font-variant-numeric:tabular-nums; }
  form.add { border:2px solid var(--accent); border-radius:8px; padding:12px; margin:4px 0; display:grid; gap:8px; grid-template-columns:1fr 1fr; }
  form.add .wide { grid-column:1/-1; } form.add label { display:grid; gap:2px; font-size:.85rem; color:var(--ink2); }
  form.add input { width:100%; box-sizing:border-box; color:var(--ink); }
  .hits { grid-column:1/-1; display:grid; gap:4px; } .hit { display:flex; gap:8px; align-items:baseline; border:1px solid var(--line); border-radius:6px; padding:4px 8px; }
  .hit span { flex:1; } .hit small { color:var(--ink2); }
  pre#job { white-space:pre-wrap; font-size:.8rem; background:var(--off); border-radius:6px; padding:8px; max-height:14em; overflow:auto; }
  form.show { border:2px solid var(--accent); border-radius:8px; padding:12px; margin:8px 0 16px; display:grid; gap:8px; }
  select.pick { font-size:.8rem; padding:2px 4px; max-width:7em; color:var(--ink2); }
  .msg { font-size:.9rem; color:var(--ink2); } .err { color:var(--accent); }
  @media (max-width:560px) { form.add { grid-template-columns:1fr; } }
</style></head><body><main>
<h1>Add tracks that aren't on Spotify</h1>
<div class="bar"><select id="show"></select><button id="newshow">＋ New show</button><span class="msg" id="count"></span>
  <span style="flex:1"></span><span class="msg" id="dirty"></span><button id="rebuild" title="Just the search index and the site's analysis cache; quick">Rebuild</button>
  <button id="finish" class="primary" title="Everything load_playlist.py does after loading: artists, albums, MusicBrainz, Wikidata, tile, rebuild. Slow; runs in the background">Finish show</button></div>
<pre id="job" hidden></pre><div id="newform"></div><div id="note"></div><div id="list"></div>
<datalist id="artists"></datalist>
<script>
let pid = null, tracks = [], djs = [], lastDj = '', dirty = false, openAt = null, editing = null;
const $ = s => document.querySelector(s);
const esc = s => (s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const dur = ms => ms ? Math.floor(ms/60000) + ':' + String(Math.floor(ms/1000)%60).padStart(2,'0') : '';
const post = (u, body) => fetch(u, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)}).then(r => r.json());

async function loadShows() {
  const shows = await (await fetch('/api/shows')).json();
  $('#show').innerHTML = shows.map(s => `<option value="${s.playlist_id}" data-note="${esc(s.description)}">${s.date} (${s.n} tracks${s.off ? ', ' + s.off + ' off Spotify' : ''})</option>`).join('');
  $('#show').value = pid ?? shows[0].playlist_id;
  await loadShow();
}
async function loadShow() {
  pid = +$('#show').value;
  const data = await (await fetch('/api/show/' + pid)).json();
  tracks = data.tracks; djs = data.djs;
  const opt = $('#show').selectedOptions[0];
  const note = opt.dataset.note.replace(/^\s*What we played for each other on [\d\/]+\.?\s*/, '').split('Playlist image:')[0].trim();
  $('#note').innerHTML = note ? `<div class="note"><b>The show's note:</b> ${esc(note)}</div>` : '';
  $('#count').textContent = tracks.length + ' tracks';
  render();
}
const djOptions = sel => '<option value="">—</option>' + djs.map(d => `<option value="${d.dj_id}" ${String(d.dj_id) === String(sel) ? 'selected' : ''}>${esc(d.name)}</option>`).join('');
function gap(i) {
  if (openAt === i) return `<div class="gap open"></div>` + form({}, i);
  return `<div class="gap"><button data-add="${i}">＋ add here</button></div>`;
}
function form(v, at) {
  const edit = editing !== null;
  return `<form class="add" data-at="${at}">
    ${edit ? '' : `<label class="wide">On Spotify? Search, or paste a Spotify link<input name="q" placeholder="title and artist" autocomplete="off"></label>
    <div class="hits wide" data-hits></div>`}
    <label class="wide">Not on Spotify: link (YouTube, usually)<input name="url" value="${esc(v.url)}" placeholder="paste it and tab out" autofocus></label>
    <label>Title<input name="title" value="${esc(v.title)}" required></label>
    <label>Artist (several: separate with ;)<input name="artist" list="artists" value="${esc(v.artist)}" required></label>
    <label>Length (m:ss, optional)<input name="duration" value="${esc(v.duration)}" placeholder="3:45"></label>
    <label>Album (optional)<input name="album" value="${esc(v.album)}"></label>
    ${djs.length ? `<label>Picked by (optional)<select name="dj_id">${djOptions(v.dj_id ?? (edit ? '' : lastDj))}</select></label>` : ''}
    <div class="wide"><button class="primary">${edit ? 'Save changes' : 'Add to the show'}</button>
      <button type="button" class="link" data-cancel>Cancel</button> <span class="msg" data-msg></span></div></form>`;
}
function render() {
  let h = gap(0);
  tracks.forEach((t, i) => {
    if (editing === i) { h += form({title:t.name, artist:t.artists, url:t.external_url, duration:dur(t.duration_ms), album:t.album, dj_id:t.dj_id ?? ''}, i); }
    else h += `<div class="row ${t.off ? 'off' : ''}"><span class="n">${i+1}</span><span class="t">${esc(t.name)}</span>
      <span class="a">${esc(t.artists)}</span><span class="d">${dur(t.duration_ms)}</span>
      ${djs.length ? `<select class="pick" data-seq="${t.sequence}" title="Picked by">${djOptions(t.dj_id ?? '')}</select>` : ''}
      ${t.off ? `<button class="link" data-edit="${i}">edit</button><button class="link" data-remove="${i}">remove</button>` : ''}</div>`;
    h += gap(i + 1);
  });
  $('#list').innerHTML = h;
  const f = $('#list form'); if (f) f.querySelector('[name=url]').focus();
  $('#dirty').textContent = dirty ? 'Changes not yet in the search index and cache' : '';
}
document.addEventListener('click', async e => {
  const d = e.target.dataset;
  if (d.add !== undefined) { openAt = +d.add; editing = null; render(); }
  if (d.cancel !== undefined) { openAt = editing = null; render(); }
  if (d.edit !== undefined) { editing = +d.edit; openAt = null; render(); }
  if (d.remove !== undefined && confirm('Remove "' + tracks[+d.remove].name + '" from this show?')) {
    const r = await post('/api/remove', {playlist_id: pid, sequence: tracks[+d.remove].sequence});
    if (r.ok) { dirty = true; await loadShows(); } else alert(r.error);
  }
});
document.addEventListener('focusout', async e => {
  if (e.target.name !== 'url' || !e.target.value.trim()) return;
  const form = e.target.form, msg = form.querySelector('[data-msg]');
  if (form.title.value && form.artist.value) return;  // don't overwrite what's typed
  msg.textContent = 'looking it up…';
  const j = await (await fetch('/api/lookup?url=' + encodeURIComponent(e.target.value))).json();
  if (j.url) e.target.value = j.url;
  if (!form.title.value) form.title.value = j.title;
  if (!form.artist.value) form.artist.value = j.artist;
  if (!form.duration.value) form.duration.value = j.duration;
  if (j.title && j.artist) showHits(form, j.artist + ' ' + j.title, 'It might be on Spotify after all:');
  msg.textContent = j.source ? 'filled in from YouTube (check it)' + (j.duration ? '' : '; no length known') : 'nothing found; fill it in by hand';
});
document.addEventListener('input', async e => {
  if (e.target.name !== 'artist') return;
  const q = e.target.value.split(';').pop().trim();
  if (q.length < 2) return;
  const names = await (await fetch('/api/artists?q=' + encodeURIComponent(q))).json();
  $('#artists').innerHTML = names.map(n => `<option value="${esc(n)}">`).join('');
});
document.addEventListener('submit', async e => {
  if (!e.target.classList.contains('add')) return;
  e.preventDefault();
  const f = e.target, body = Object.fromEntries(new FormData(f));
  Object.assign(body, {playlist_id: pid}); if (editing === null) lastDj = body.dj_id || '';
  const url = editing !== null ? '/api/edit' : '/api/insert';
  if (editing !== null) body.sequence = tracks[editing].sequence; else body.position = +f.dataset.at;
  const r = await post(url, body);
  if (!r.ok) { f.querySelector('[data-msg]').innerHTML = `<span class="err">${esc(r.error)}</span>`; return; }
  dirty = true; openAt = editing = null; await loadShows();
});
let searchTimer = null;
async function showHits(form, q, note) {
  const box = form.querySelector('[data-hits]'); if (!box) return;
  if (!q.trim()) { box.innerHTML = ''; return; }
  const j = await (await fetch('/api/spotify?q=' + encodeURIComponent(q))).json();
  box.innerHTML = (note && j.hits.length ? `<span class="msg">${note}</span>` : '') +
    (j.hits.map(h => `<div class="hit"><span>${esc(h.name)} <small>${esc(h.artists)} · ${esc(h.album)} ${h.year ? '(' + h.year + ')' : ''} ${h.duration}</small></span>
      <button type="button" data-spotify="${h.id}">Add this</button></div>`).join('') ||
    `<span class="msg">${j.error ? 'Spotify search failed: ' + esc(j.error) : 'nothing on Spotify for that'}</span>`);
}
document.addEventListener('input', e => {
  if (e.target.name !== 'q') return;
  clearTimeout(searchTimer);
  const f = e.target.form, q = e.target.value;
  searchTimer = setTimeout(() => showHits(f, q), 400);
});
document.addEventListener('click', async e => {
  const id = e.target.dataset.spotify; if (!id) return;
  const f = e.target.closest('form'); e.target.disabled = true;
  const dj = f.querySelector('[name=dj_id]')?.value || ''; lastDj = dj;
  const r = await post('/api/insert', {playlist_id: pid, position: +f.dataset.at, spotify: id, dj_id: dj});
  if (!r.ok) { e.target.disabled = false; alert(r.error); return; }
  dirty = true; openAt = null; await loadShows();
});
$('#newshow').addEventListener('click', () => {
  const today = new Date(); const iso = new Date(today - today.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  $('#newform').innerHTML = `<form class="show">
    <label>Date<input type="date" name="date" value="${iso}" required></label>
    <label>Note (optional; what happened, who was new, what you'd like remembered)<input name="note"></label>
    <label>Playlist image: what it is and who made it (optional)<input name="credit" placeholder="Blue jay by Charley Harper"></label>
    <label>Image file (optional)<input type="file" name="image" accept="image/*"></label>
    <label>Who was in the room, in order (optional)<input name="djs" placeholder="Heath, Joe"></label>
    <div><button class="primary">Make the show</button> <button type="button" class="link" id="cancelshow">Cancel</button> <span class="msg" id="showmsg"></span></div></form>`;
});
document.addEventListener('click', e => { if (e.target.id === 'cancelshow') $('#newform').innerHTML = ''; });
document.addEventListener('submit', async e => {
  if (!e.target.classList.contains('show')) return;
  e.preventDefault();
  const r = await (await fetch('/api/show', {method: 'POST', body: new FormData(e.target)})).json();
  if (!r.ok) { $('#showmsg').innerHTML = `<span class="err">${esc(r.error)}</span>`; return; }
  if (r.note) alert(r.note);
  $('#newform').innerHTML = ''; pid = r.playlist_id; await loadShows();
});
$('#finish').addEventListener('click', async () => {
  const r = await post('/api/finish', {playlist_id: pid});
  if (!r.ok) { alert(r.error); return; }
  const job = $('#job'); job.hidden = false;
  const poll = async () => {
    const j = await (await fetch('/api/job')).json();
    job.textContent = j.lines.join('\n'); job.scrollTop = job.scrollHeight;
    if (j.running) setTimeout(poll, 1500); else { dirty = false; render(); }
  };
  poll();
});
document.addEventListener('change', async e => {
  if (!e.target.classList.contains('pick')) return;
  const r = await post('/api/dj', {playlist_id: pid, sequence: +e.target.dataset.seq, dj_id: e.target.value});
  if (!r.ok) alert(r.error); else dirty = true;
});
$('#show').addEventListener('change', () => { openAt = editing = null; loadShow(); });
$('#rebuild').addEventListener('click', async () => {
  $('#dirty').textContent = 'rebuilding…'; await post('/api/rebuild', {}); dirty = false; render();
  $('#dirty').textContent = 'Search index and cache rebuilt';
});
loadShows();
</script></main></body></html>
"""

if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5051
    print(f"Add off-Spotify tracks: http://127.0.0.1:{port}  (writes {DB}; Ctrl-C to stop)")
    app.run(host='127.0.0.1', port=port, debug=False)
