"""A local page for adding tracks that aren't on Spotify to a show: `python add_web.py`, then open http://127.0.0.1:5051.

Pick a show, click "＋ add here" between two tracks (or at the end), paste the YouTube link (it fills in the title,
the artist and, with a YOUTUBE_API_KEY, the length), fix whatever's wrong, and save. The track goes into the show at
that spot and counts like any other (see offspotify.py). The page also shows the show's own note, since older shows
said what was missing there ("you'll have to imagine ...").

Local only: it listens on 127.0.0.1, it is a separate Flask app that app.py never imports, and it writes birdnest.db
directly (git is the undo; don't run it while load_playlist.py is). Saved changes reach the site's search index and
analysis cache when you press "Update search" (or run Enrich show), and the site when you deploy.
"""
import html
import sys
import threading

from flask import Flask, jsonify, redirect, request, send_file

import export_spotify
import finish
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
    return jsonify({'tracks': offspotify.show_tracks(con, playlist_id), 'djs': offspotify.show_djs(con, playlist_id),
                    'meta': offspotify.show_meta(con, playlist_id)})


def _new_djs(e):
    """A 409 the page answers by asking whether to create these DJs (and showing look-alikes) and resending with create."""
    return jsonify({'ok': False, 'confirm_new_djs': e.names, 'similar': e.suggestions}), 409


@app.get('/api/image/<date>')
def api_image(date):
    """The show's picture, for the details box."""
    path = offspotify.image_path(date) if date.replace('-', '').isdigit() else None
    if not path:
        return ('', 404)
    return send_file(path, max_age=0)


# --- sending a show to Spotify (export_spotify.py) ---------------------------------------------------------------

def _port():
    return int(request.environ.get('SERVER_PORT') or 5051)


def _spotify_login():
    """The JSON that tells the page to go log in to Spotify."""
    try:
        url = export_spotify.auth_manager(_port()).get_authorize_url()
    except Exception as e:  # no SPOTIPY_CLIENT_ID / SPOTIPY_CLIENT_SECRET in this shell
        return jsonify({'ok': False, 'error': f'Can\'t log in to Spotify from here: {e}'}), 400
    return jsonify({'ok': False, 'login': url}), 401


@app.get('/spotify/callback')
def spotify_callback():
    code = request.args.get('code')
    if code:
        export_spotify.auth_manager(_port()).get_access_token(code, as_dict=False, check_cache=False)
    return redirect('/')


@app.get('/api/export/<int:playlist_id>')
def api_export_preview(playlist_id):
    """What sending would do, for the page to confirm."""
    try:
        logged_in = export_spotify.user_client(_port()) is not None
    except Exception:
        logged_in = False
    if not logged_in:  # nothing to confirm yet: the page goes straight to logging in
        r, status = _spotify_login()
        return jsonify(r.get_json()), 200
    con = db()
    p = export_spotify.plan(con, playlist_id)
    return jsonify({'name': p['name'], 'description': p['description'], 'count': len(p['uris']), 'warnings': p['warnings'],
                    'missing': [{'title': t, 'artists': a} for t, a, _ in p['missing']], 'spotify_url': p['spotify_url'],
                    'has_image': bool(offspotify.image_path(p['date']))})


@app.post('/api/export/<int:playlist_id>')
def api_export(playlist_id):
    try:
        sp = export_spotify.user_client(_port())
    except Exception:
        sp = None
    if sp is None:
        return _spotify_login()
    con = db()
    try:
        return jsonify({'ok': True, **export_spotify.send(sp, con, playlist_id, update=bool((request.get_json() or {}).get('update')))})
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 400
    except Exception as e:  # Spotify said no (permissions, rate limit, offline)
        return jsonify({'ok': False, 'error': f'Spotify: {e}'}), 502
    finally:
        con.close()


@app.post('/api/djs/check')
def api_djs_check():
    return jsonify(offspotify.check_djs(db(), offspotify.parse_dj_names(request.get_json().get('djs', ''))))


@app.post('/api/show/<int:playlist_id>/meta')
def api_show_meta(playlist_id):
    """Note, image credit, image file and DJs of a show, whenever."""
    f = request.form
    con = db()
    try:
        names = offspotify.parse_dj_names(f.get('djs', ''))
        if f.get('djs') is not None:
            offspotify.set_show_djs(con, playlist_id, names, create=f.get('create') == '1')
        offspotify.update_show(con, playlist_id, f.get('note', ''), f.get('credit', ''))
        image = request.files.get('image')
        if image and image.filename:
            offspotify.save_image(offspotify.show_meta(con, playlist_id)['date'], image.filename, image.read())
            import make_tiles
            make_tiles.main()
        con.commit()
        return jsonify({'ok': True})
    except offspotify.NewDJs as e:
        con.rollback()
        return _new_djs(e)
    except ValueError as e:
        con.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 400
    finally:
        con.close()


@app.post('/api/show/<int:playlist_id>/dj')
def api_show_add_dj(playlist_id):
    """Somebody joined: add them to the show's DJs; returns their dj_id."""
    j = request.get_json()
    con = db()
    try:
        dj_id = offspotify.add_show_dj(con, playlist_id, ' '.join(j.get('name', '').split()), create=bool(j.get('create')))
        con.commit()
        return jsonify({'ok': True, 'dj_id': dj_id})
    except offspotify.NewDJs as e:
        con.rollback()
        return _new_djs(e)
    finally:
        con.close()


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
    return (j.get('title'), j.get('artist'), j.get('url') or '', j.get('duration') or '', j.get('album') or '', int(j['dj_id']) if j.get('dj_id') else None, j.get('year') or None)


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
        names = offspotify.parse_dj_names(f.get('djs', ''))
        new = [c for c in offspotify.check_djs(con, names) if c['dj_id'] is None]
        if new and f.get('create') != '1':  # ask before making a show with DJs nobody has heard of
            return _new_djs(offspotify.NewDJs([c['name'] for c in new], {c['name']: c['similar'] for c in new}))
        pid = offspotify.create_show(con, f.get('date'), f.get('note', ''), f.get('credit', ''))
        offspotify.set_show_djs(con, pid, names, create=True)
        image = request.files.get('image')
        if image and image.filename:
            offspotify.save_image(f.get('date'), image.filename, image.read())
        con.commit()
        return jsonify({'ok': True, 'playlist_id': pid})
    except ValueError as e:
        con.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 400
    finally:
        con.close()


JOB = {'running': False, 'lines': [], 'title': ''}


@app.post('/api/finish')
def api_finish():
    """The post-load jobs for a show, in the background: poll /api/job."""
    if JOB['running']:
        return jsonify({'ok': False, 'error': 'already running'}), 409
    pid = request.get_json()['playlist_id']
    JOB.update(running=True, lines=[], title=offspotify.show_meta(db(), pid)['date'])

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
  button { cursor:pointer; } button:disabled { opacity:.4; cursor:not-allowed; filter:saturate(.3); } button.primary { background:var(--accent); color:#fff; border-color:var(--accent); }
  button.link { border:0; background:none; color:var(--accent); padding:2px 6px; }
  h1 { font-size:1.3rem; margin:0 0 12px; }
  .bar { display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin-bottom:12px; }
  .note { background:var(--off); border-radius:6px; padding:8px 12px; margin:8px 0 16px; }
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
  form.add .manual { grid-column:1/-1; display:grid; gap:8px; grid-template-columns:1fr 1fr; } form.add .manual[hidden] { display:none; }
  .hits { grid-column:1/-1; display:grid; gap:4px; } .hit { display:flex; gap:8px; align-items:baseline; border:1px solid var(--line); border-radius:6px; padding:4px 8px; }
  .hit span { flex:1; } .hit small { color:var(--ink2); }
  #top { position:sticky; top:0; z-index:5; background:var(--bg); padding:8px 0 4px; border-bottom:1px solid var(--line); max-height:60vh; overflow-y:auto; margin-bottom:8px; }
  .room { display:flex; gap:12px; align-items:flex-start; } .room .info { flex:1; min-width:0; }
  form.show label { display:grid; gap:2px; font-size:.85rem; color:var(--ink2); } form.show input[type=text], form.show input:not([type]) { width:100%; box-sizing:border-box; color:var(--ink); font-size:1rem; }
  .room img.cover { width:72px; height:72px; object-fit:cover; border-radius:6px; border:1px solid var(--line); flex:none; }
  .room .cover.none { display:grid; place-items:center; width:72px; height:72px; border:1px dashed var(--line); border-radius:6px; color:var(--ink2); font-size:.7rem; text-align:center; flex:none; }
  #top .bar { margin-bottom:6px; } #top .note { margin:6px 0; } #top form.show { margin:6px 0; }
  #jobpanel { position:fixed; right:16px; bottom:16px; z-index:20; width:min(440px, calc(100vw - 32px)); background:var(--bg); border:1px solid var(--line);
    border-radius:8px; box-shadow:0 6px 24px rgba(0,0,0,.35); }
  #jobpanel .jobhead { display:flex; gap:8px; align-items:center; padding:6px 10px; border-bottom:1px solid var(--line); }
  #jobpanel.min pre { display:none; } #jobpanel.min .jobhead { border-bottom:0; }
  pre#job { white-space:pre-wrap; font-size:.78rem; margin:0; padding:8px 10px; max-height:40vh; overflow:auto; }
  form.show { border:2px solid var(--accent); border-radius:8px; padding:12px; margin:8px 0 16px; display:grid; gap:8px; }
  select.pick { font-size:.8rem; padding:2px 4px; max-width:8em; color:var(--ink2); }
  dialog { border:2px solid var(--accent); border-radius:10px; background:var(--bg); color:var(--ink); padding:16px 18px; max-width:min(34rem, calc(100vw - 32px)); }
  dialog::backdrop { background:rgba(0,0,0,.4); } dialog h2 { margin:0 0 8px; font-size:1.1rem; } dialog .body { max-height:60vh; overflow-y:auto; margin-bottom:12px; }
  dialog ul { margin:4px 0 8px; padding-left:1.2em; } dialog input { width:100%; box-sizing:border-box; font-size:1rem; margin-top:4px; }
  dialog .buttons { display:flex; gap:8px; justify-content:flex-end; } dialog p { margin:6px 0; }
  .msg { font-size:.9rem; color:var(--ink2); } .err { color:var(--accent); }
  @media (max-width:560px) { form.add, form.add .manual { grid-template-columns:1fr; } }
</style></head><body><main>
<h1>Add tracks that aren't on Spotify</h1>
<div id="top"><div class="bar"><select id="show"></select><button id="newshow">＋ New show</button><span class="msg" id="count"></span>
  <span style="flex:1"></span><span class="msg" id="dirty"></span><button id="rebuild" title="Makes the site's search find the tracks you added or changed (and refreshes its stats). Quick. Enrich show does this too, so you only need it after small edits.">Update search</button>
  <button id="send" title="Makes (or updates) this show's playlist on your Spotify: its tracks that are on Spotify, the description and the picture. Spotify can't put it in a folder; drag it into Bird Conferences yourself.">Send to Spotify</button>
  <button id="finish" class="primary" title="Everything load_playlist.py does after loading: artists, albums, MusicBrainz, Wikidata, tile, rebuild. Slow; runs in the background. Nothing is published: the site changes when you commit birdnest.db and deploy">Enrich show</button></div>
<div id="note"></div></div>
<div id="newform"></div><div id="list"></div>
<aside id="jobpanel" hidden><div class="jobhead"><b id="jobtitle"></b><span class="msg" id="jobstate"></span><span style="flex:1"></span>
  <button class="link" id="jobmin" title="Collapse or expand">–</button><button class="link" id="jobclose" title="Close" hidden>×</button></div>
  <pre id="job"></pre></aside>
<dialog id="dlg"><form method="dialog"><h2 id="dlgtitle"></h2><div class="body" id="dlgbody"></div><div class="buttons"><button value="cancel" id="dlgcancel" formnovalidate>Cancel</button><button value="ok" id="dlgok" class="primary">OK</button></div></form></dialog>
<datalist id="artists"></datalist>
<script>
let pid = null, tracks = [], djs = [], meta = {}, dirty = false, openAt = null, editing = null;
const $ = s => document.querySelector(s);
const esc = s => (s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const dur = ms => ms ? Math.floor(ms/60000) + ':' + String(Math.floor(ms/1000)%60).padStart(2,'0') : '';
// A page's own dialog in place of alert/confirm/prompt. ask({title, body, ok, cancel, field}) resolves true/false, or with
// field ({label, value}) the typed text or null; cancel: null makes it a notice with one button.
function ask({title, body = '', ok = 'OK', cancel = 'Cancel', field = null}) {
  const d = $('#dlg');
  $('#dlgtitle').textContent = title;
  $('#dlgbody').innerHTML = body + (field ? `<label>${esc(field.label)}<input id="dlgfield" value="${esc(field.value || '')}" autocomplete="off"></label>` : '');
  $('#dlgok').textContent = ok; $('#dlgcancel').textContent = cancel || ''; $('#dlgcancel').hidden = !cancel;
  return new Promise(resolve => {
    d.addEventListener('close', () => resolve(d.returnValue === 'ok' ? (field ? $('#dlgfield').value : true) : (field ? null : false)), {once: true});
    d.returnValue = 'cancel'; d.showModal();
    (field ? $('#dlgfield') : $('#dlgok')).focus();
  });
}
const tell = (title, body) => ask({title, body, cancel: null});
const post = (u, body) => fetch(u, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)}).then(r => r.json());

async function loadShows() {
  const shows = await (await fetch('/api/shows')).json();
  $('#show').innerHTML = shows.map(s => `<option value="${s.playlist_id}" data-note="${esc(s.description)}">${s.date} (${s.n} tracks${s.off ? ', ' + s.off + ' off Spotify' : ''})</option>`).join('');
  $('#show').value = pid ?? shows[0].playlist_id;
  await loadShow();
}
const coverUrl = () => `/api/image/${meta.date}?v=${imgV}`;
const coverBox = () => meta.has_image ? `<img class="cover" id="cover" src="${coverUrl()}" alt="">` : '<div class="cover none" id="cover">no image yet</div>';
let imgV = Date.now();
function renderRoom(editing) {
  if (editing) {
    $('#note').innerHTML = `<form class="show meta"><b>Show details</b>
      <div class="room">${coverBox()}<div class="info" style="display:grid;gap:8px">
      <label>Who was in the room, in the order they joined (anyone new gets confirmed first)<input name="djs" value="${esc(djs.map(d => d.name).join(', '))}"></label>
      <label>Note<input name="note" value="${esc(meta.note)}"></label>
      <label>Playlist image: what it is and who made it<input name="credit" value="${esc(meta.credit)}" placeholder="Blue jay by Charley Harper"></label>
      <label>Image file ${meta.has_image ? '(choose another to replace the one shown)' : '(none yet)'}<input type="file" name="image" accept="image/*"></label></div></div>
      <div><button class="primary">Save</button> <button type="button" class="link" id="cancelmeta">Cancel</button> <span class="msg" id="metamsg"></span></div></form>`;
    $('#note input[name=image]').addEventListener('change', e => {  // show the new picture before saving
      const f = e.target.files[0]; if (!f) return;
      const box = $('#cover'), img = document.createElement('img');
      img.className = 'cover'; img.id = 'cover'; img.src = URL.createObjectURL(f); box.replaceWith(img);
    });
    return;
  }
  $('#note').innerHTML = `<div class="note room">${coverBox()}<div class="info"><div><b>In the room:</b> ${djs.length ? djs.map(d => esc(d.name)).join(' → ') : '<i>nobody listed yet</i>'}
    <button class="link" id="editshow">Edit show details</button></div>
    ${meta.note ? `<div><b>Note:</b> ${esc(meta.note)}</div>` : ''}
    ${meta.credit ? `<div><b>Playlist image:</b> ${esc(meta.credit)}${meta.has_image ? '' : ' <i>(no image file yet)</i>'}</div>` : (meta.has_image ? '' : '<div><i>No image or credit yet: you can add them once you find the bird.</i></div>')}
    ${meta.spotify_url ? `<div><b>On Spotify:</b> <a href="${esc(meta.spotify_url)}" target="_blank" rel="noopener">${esc(meta.spotify_url)}</a></div>` : ''}</div></div>`;
}
function askNewDjs(r) {
  const items = r.confirm_new_djs.map(n => `<li>${esc(n)}${r.similar[n] && r.similar[n].length ? ` <i>(did you mean ${esc(r.similar[n].join(' or '))}?)</i>` : ''}</li>`).join('');
  return ask({title: 'Not in the DJ list yet', body: `<ul>${items}</ul><p>Create them as new DJs, or go back and fix the spelling?</p>`, ok: 'Create them', cancel: 'Fix the spelling'});
}
async function postForm(url, fd) {  // asks before creating DJs nobody has heard of
  let r = await (await fetch(url, {method: 'POST', body: fd})).json();
  if (r.confirm_new_djs) {
    if (!await askNewDjs(r)) return {ok: false, error: 'Not saved: fix the DJ names and try again.'};
    fd.set('create', '1');
    r = await (await fetch(url, {method: 'POST', body: fd})).json();
  }
  return r;
}
async function newDj() {  // somebody joined mid-show; returns their dj_id or null
  const name = ((await ask({title: 'Who joined?', field: {label: 'Name'}, ok: 'Add'})) || '').trim();
  if (!name) return null;
  let r = await post(`/api/show/${pid}/dj`, {name});
  if (r.confirm_new_djs) {
    if (!await askNewDjs(r)) return null;
    r = await post(`/api/show/${pid}/dj`, {name, create: true});
  }
  if (!r.ok) { await tell('Could not add', esc(r.error || 'something went wrong')); return null; }
  djs = (await (await fetch('/api/show/' + pid)).json()).djs; dirty = true;
  renderRoom();
  return r.dj_id;
}
async function loadShow() {
  pid = +$('#show').value;
  const data = await (await fetch('/api/show/' + pid)).json();
  tracks = data.tracks; djs = data.djs;
  meta = data.meta; imgV = Date.now();
  renderRoom();
  $('#count').textContent = tracks.length + ' tracks';
  render();
}
const djOptions = sel => '<option value="">—</option>' + djs.map(d => `<option value="${d.dj_id}" ${String(d.dj_id) === String(sel) ? 'selected' : ''}>${esc(d.name)}</option>`).join('') + '<option value="__new">＋ someone new…</option>';
function gap(i) {
  if (openAt === i) return `<div class="gap open"></div>` + form({}, i);
  return `<div class="gap"><button data-add="${i}">＋ add here</button></div>`;
}
// Who probably picks the track going in at row `at`: look one row back only, at who picked that, and take whoever
// followed that DJ most recently earlier in this show (the circuit doesn't always run in the order they started).
// Before anyone has followed them, the next DJ in the room's list; the first pick goes to the first DJ.
function guessDj(at) {
  if (!djs.length) return '';
  if (at === 0) return djs[0].dj_id;
  const prev = tracks[at - 1]?.dj_id;
  if (!prev) return '';
  for (let i = at - 2; i >= 0; i--) {
    const next = tracks[i + 1]?.dj_id;
    if (tracks[i].dj_id === prev && next && next !== prev) return next;
  }
  const k = djs.findIndex(d => d.dj_id === prev);
  return k < 0 ? '' : djs[(k + 1) % djs.length].dj_id;
}
function form(v, at) {
  const edit = editing !== null;
  return `<form class="add" data-at="${at}">
    ${edit ? '' : `<label class="wide">Add a track: search Spotify, or paste a Spotify or YouTube link<input name="q" autocomplete="off" autofocus placeholder="title and artist, or a link"></label>
    <div class="hits wide" data-hits></div>`}
    <div class="manual" ${edit ? '' : 'hidden'}>
      <label class="wide">Link where it can be heard (YouTube, usually)<input name="url" value="${esc(v.url)}"></label>
      <label>Title<input name="title" value="${esc(v.title)}" required></label>
      <label>Artist (several: separate with ;)<input name="artist" list="artists" value="${esc(v.artist)}" required></label>
      <label>Length (m:ss, optional)<input name="duration" value="${esc(v.duration)}" placeholder="3:45"></label>
      <label>Album (optional)<input name="album" value="${esc(v.album)}"></label>
      <label title="The year of the recording or performance, if you know it. The site uses it for song age (Era).">Year (optional)<input name="year" value="${esc(String(v.year ?? ''))}" inputmode="numeric" maxlength="4" placeholder="1965"></label>
    </div>
    <label title="Guessed from who followed the previous picker earlier in this show">Picked by (optional)<select name="dj_id">${djOptions(v.dj_id ?? (edit ? '' : guessDj(at)))}</select></label>
    <div class="wide"><button class="primary" data-submit ${edit ? '' : 'hidden'}>${edit ? 'Save changes' : 'Add to the show'}</button>
      <button type="button" class="link" data-cancel>Cancel</button> <span class="msg" data-msg></span></div></form>`;
}
function render() {
  let h = gap(0);
  tracks.forEach((t, i) => {
    if (editing === i) { h += form({title:t.name, artist:t.artists, url:t.external_url, duration:dur(t.duration_ms), album:t.album, year:t.year, dj_id:t.dj_id ?? ''}, i); }
    else h += `<div class="row ${t.off ? 'off' : ''}"><span class="n">${i+1}</span><span class="t">${esc(t.name)}</span>
      <span class="a">${esc(t.artists)}</span><span class="d">${dur(t.duration_ms)}</span>
      <select class="pick" data-seq="${t.sequence}" title="Who picked this">${djOptions(t.dj_id ?? '')}</select>
      ${t.off ? `<button class="link" data-edit="${i}">edit</button><button class="link" data-remove="${i}">remove</button>` : ''}</div>`;
    h += gap(i + 1);
  });
  $('#list').innerHTML = h;
  const f = $('#list form'); if (f) f.querySelector('[name=url]').focus();
  $('#dirty').textContent = dirty ? 'Search hasn\'t seen your changes yet' : '';
}
document.addEventListener('click', async e => {
  const d = e.target.dataset;
  if (d.add !== undefined) { openAt = +d.add; editing = null; render(); }
  if (d.cancel !== undefined) { openAt = editing = null; render(); }
  if (d.edit !== undefined) { editing = +d.edit; openAt = null; render(); }
  if (d.remove !== undefined && await ask({title: 'Remove this track?', body: `<p>${esc(tracks[+d.remove].name)}</p><p>It comes out of this show only.</p>`, ok: 'Remove'})) {
    const r = await post('/api/remove', {playlist_id: pid, sequence: tracks[+d.remove].sequence});
    if (r.ok) { dirty = true; await loadShows(); } else await tell('Could not remove', esc(r.error));
  }
});
function openManual(form) {
  form.querySelector('.manual').hidden = false; form.querySelector('[data-submit]').hidden = false;
}
async function fillFromLink(form, url) {  // a link that isn't Spotify's: show the by-hand fields, filled in as far as YouTube knows
  openManual(form);
  const msg = form.querySelector('[data-msg]');
  form.url.value = url;
  msg.textContent = 'looking it up…';
  const j = await (await fetch('/api/lookup?url=' + encodeURIComponent(url))).json();
  if (j.url) form.url.value = j.url;
  if (!form.title.value) form.title.value = j.title;
  if (!form.artist.value) form.artist.value = j.artist;
  if (!form.duration.value) form.duration.value = j.duration;
  if (j.title && j.artist) showHits(form, j.artist + ' ' + j.title, 'It might be on Spotify after all:', true);
  msg.textContent = j.source ? 'filled in from YouTube (check it)' + (j.duration ? '' : '; no length known') : 'nothing found at that link; fill it in by hand';
  (form.title.value ? form.artist : form.title).focus();
}
document.addEventListener('focusout', e => {
  if (e.target.name !== 'url' || !e.target.value.trim() || e.target.form.title.value) return;
  fillFromLink(e.target.form, e.target.value.trim());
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
  Object.assign(body, {playlist_id: pid});
  const url = editing !== null ? '/api/edit' : '/api/insert';
  if (editing !== null) body.sequence = tracks[editing].sequence; else body.position = +f.dataset.at;
  const r = await post(url, body);
  if (!r.ok) { f.querySelector('[data-msg]').innerHTML = `<span class="err">${esc(r.error)}</span>`; return; }
  dirty = true; openAt = editing = null; await loadShows();
});
let searchTimer = null;
async function showHits(form, q, note, byLink) {
  const box = form.querySelector('[data-hits]'); if (!box) return;
  if (!q.trim()) { box.innerHTML = ''; return; }
  const j = await (await fetch('/api/spotify?q=' + encodeURIComponent(q))).json();
  box.innerHTML = (note && j.hits.length ? `<span class="msg">${note}</span>` : '') +
    (j.hits.map(h => `<div class="hit"><span>${esc(h.name)} <small>${esc(h.artists)} · ${esc(h.album)} ${h.year ? '(' + h.year + ')' : ''} ${h.duration}</small></span>
      <button type="button" data-spotify="${h.id}">Add this</button></div>`).join('') ||
    (byLink ? '' : `<span class="msg">${j.error ? 'Spotify search failed: ' + esc(j.error) : 'nothing on Spotify for that'}</span>`)) +
    (form.querySelector('.manual').hidden ? `<div><button type="button" class="link" data-manual>Not on Spotify? Enter it by hand</button></div>` : '');
}
const isLink = v => /^https?:\/\//i.test(v) && !/open\.spotify\.com/i.test(v);
document.addEventListener('input', e => {
  if (e.target.name !== 'q') return;
  clearTimeout(searchTimer);
  const f = e.target.form, q = e.target.value.trim();
  searchTimer = setTimeout(() => isLink(q) ? fillFromLink(f, q) : showHits(f, q), isLink(q) || /open\.spotify\.com/.test(q) ? 100 : 400);
});
document.addEventListener('keydown', e => {  // Enter in the box searches now; it doesn't submit the form
  if (e.key !== 'Enter' || e.target.name !== 'q') return;
  e.preventDefault(); clearTimeout(searchTimer);
  const q = e.target.value.trim();
  isLink(q) ? fillFromLink(e.target.form, q) : showHits(e.target.form, q);
});
document.addEventListener('click', e => {
  if (e.target.dataset.manual === undefined) return;
  const f = e.target.closest('form'), q = f.q.value.trim();
  openManual(f); e.target.parentElement.remove();
  if (q && !f.title.value && !f.artist.value) {
    const m = q.split(/\s[-–—]\s/);   // "Artist - Title"
    if (m.length === 2) { f.artist.value = m[0]; f.title.value = m[1]; } else f.title.value = q;
  }
  (f.title.value ? f.artist : f.title).focus();
});
document.addEventListener('click', async e => {
  const id = e.target.dataset.spotify; if (!id) return;
  const f = e.target.closest('form'); e.target.disabled = true;
  const dj = f.querySelector('[name=dj_id]')?.value || '';
  const r = await post('/api/insert', {playlist_id: pid, position: +f.dataset.at, spotify: id, dj_id: dj});
  if (!r.ok) { e.target.disabled = false; await tell('Could not add', esc(r.error)); return; }
  dirty = true; openAt = null; await loadShows();
});
$('#newshow').addEventListener('click', () => {
  const today = new Date(); const iso = new Date(today - today.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  $('#newform').innerHTML = `<form class="show">
    <label>Date<input type="date" name="date" value="${iso}" required></label>
    <label>Note (optional; what happened, who was new, what you'd like remembered)<input name="note"></label>
    <label>Playlist image: what it is and who made it (optional)<input name="credit" placeholder="Blue jay by Charley Harper"></label>
    <label>Image file (optional)<input type="file" name="image" accept="image/*"></label>
    <label>Who was in the room so far, in order (add anyone who joins later; new names get confirmed)<input name="djs" placeholder="Heath, Joe"></label>
    <div><button class="primary">Make the show</button> <button type="button" class="link" id="cancelshow">Cancel</button> <span class="msg" id="showmsg"></span></div></form>`;
});
document.addEventListener('click', e => {
  if (e.target.id === 'cancelshow') $('#newform').innerHTML = '';
  if (e.target.id === 'editshow') renderRoom(true);
  if (e.target.id === 'cancelmeta') renderRoom();
});
document.addEventListener('submit', async e => {
  if (!e.target.classList.contains('meta')) return;
  e.preventDefault();
  const r = await postForm(`/api/show/${pid}/meta`, new FormData(e.target));
  if (!r.ok) { $('#metamsg').innerHTML = `<span class="err">${esc(r.error)}</span>`; return; }
  dirty = true; await loadShows();
});
document.addEventListener('submit', async e => {
  if (!e.target.classList.contains('show') || e.target.classList.contains('meta')) return;
  e.preventDefault();
  const r = await postForm('/api/show', new FormData(e.target));
  if (!r.ok) { $('#showmsg').innerHTML = `<span class="err">${esc(r.error)}</span>`; return; }
  $('#newform').innerHTML = ''; pid = r.playlist_id; await loadShows();
});
let jobTimer = null;
async function pollJob() {  // the finish job's log, in the floating panel; also picks up a job already running when the page loads
  clearTimeout(jobTimer);
  const j = await (await fetch('/api/job')).json();
  if (!j.running && !j.lines.length) return;
  const panel = $('#jobpanel'), pre = $('#job'), atEnd = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 30;
  panel.hidden = false;
  $('#jobtitle').textContent = 'Enriching ' + (j.title || 'show');
  $('#jobstate').textContent = j.running ? 'running…' : (j.lines.some(l => l.includes('FAILED')) ? 'done, with failures' : 'done');
  $('#finish').disabled = j.running; $('#finish').textContent = j.running ? 'Enriching…' : 'Enrich show'; $('#jobclose').hidden = j.running;
  pre.textContent = j.lines.join('\n'); if (atEnd) pre.scrollTop = pre.scrollHeight;
  if (j.running) jobTimer = setTimeout(pollJob, 1500); else { dirty = false; render(); }
}
async function sendToSpotify() {
  const p = await (await fetch('/api/export/' + pid)).json();
  if (p.error) { await tell('Spotify', esc(p.error)); return; }
  if (p.login) {  // not logged in: go straight there, and come back to this show's confirmation
    try { sessionStorage.setItem('sendAfterLogin', String(pid)); } catch (e) {}
    $('#count').textContent = 'Logging in to Spotify…'; location.href = p.login; return;
  }
  if (!p.count) { await tell('Nothing to send', "<p>None of this show's tracks are on Spotify.</p>"); return; }
  const update = !!p.spotify_url;
  const left = p.missing.length ? `<p>Leaving out ${p.missing.length} that are not on Spotify:</p><ul>${p.missing.map(m => `<li>${esc(m.title)} <i>by ${esc(m.artists)}</i></li>`).join('')}</ul>` : '';
  const body = `<p><b>${esc(p.name)}</b></p><p>${p.count} tracks.</p>${left}<p><b>Description:</b> ${esc(p.description)}</p>
    <p>${p.has_image ? "The show's picture goes up as the cover." : 'No picture for this show yet, so no cover.'}</p>${p.warnings.map(w => `<p><i>Note: ${esc(w)}</i></p>`).join('')}`;
  const title = update ? "Replace this show's playlist on Spotify?" : 'Make this playlist on your Spotify (public)?';
  if (!await ask({title, body: update ? '<p>It is already there: its tracks, description and picture are replaced.</p>' + body : body, ok: update ? 'Replace' : 'Make it'})) return;
  $('#send').disabled = true; $('#send').textContent = 'Sending…';
  const r = await post('/api/export/' + pid, {update});
  $('#send').disabled = false; $('#send').textContent = 'Send to Spotify';
  if (!r.ok) { await tell('Not sent', esc(r.error || 'something went wrong')); return; }
  await loadShow();
  await tell(r.created ? 'Made' : 'Updated', `<p><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.url)}</a></p><p>${r.count} tracks.</p><p>Drag it into the Bird Conferences folder in Spotify (its API cannot do that).</p>${r.warnings.map(w => `<p><i>${esc(w)}</i></p>`).join('')}`);
}
$('#send').addEventListener('click', sendToSpotify);
$('#finish').addEventListener('click', async () => {
  const r = await post('/api/finish', {playlist_id: pid});
  if (!r.ok) { await tell('Could not start', esc(r.error)); return; }
  $('#jobpanel').classList.remove('min'); pollJob();
});
$('#jobmin').addEventListener('click', () => $('#jobpanel').classList.toggle('min'));
$('#jobclose').addEventListener('click', () => { $('#jobpanel').hidden = true; });
document.addEventListener('change', async e => {
  const el = e.target;
  const isPick = el.classList.contains('pick'), isForm = el.name === 'dj_id';
  if (!isPick && !isForm) return;
  if (el.value === '__new') {
    const id = await newDj();
    if (isPick) { el.innerHTML = djOptions(id || ''); if (!id) return; el.value = id; }
    else { el.innerHTML = djOptions(id || ''); return; }
  }
  if (isPick) {
    const r = await post('/api/dj', {playlist_id: pid, sequence: +el.dataset.seq, dj_id: el.value});
    if (!r.ok) await tell('Could not save', esc(r.error)); else dirty = true;
    await loadShow();
  }
});
$('#show').addEventListener('change', () => { openAt = editing = null; loadShow(); });
$('#rebuild').addEventListener('click', async () => {
  $('#dirty').textContent = 'updating search…'; await post('/api/rebuild', {}); dirty = false; render();
  $('#dirty').textContent = 'Search updated';
});
loadShows().then(() => {  // back from logging in to Spotify: pick the show up where it was
  let again = null;
  try { again = sessionStorage.getItem('sendAfterLogin'); sessionStorage.removeItem('sendAfterLogin'); } catch (e) {}
  if (again && [...$('#show').options].some(o => o.value === again)) { $('#show').value = again; loadShow().then(sendToSpotify); }
});
pollJob();
</script></main></body></html>
"""

if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5051
    print(f"Add off-Spotify tracks: http://127.0.0.1:{port}  (writes {DB}; Ctrl-C to stop)")
    app.run(host='127.0.0.1', port=port, debug=False)
