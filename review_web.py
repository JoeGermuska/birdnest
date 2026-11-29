"""A local page for the review queue: `python writing.py review --web` (or `python review_web.py`).

The terminal loop is good for a decision at a time; this is for batches: type a regular expression, see every borderline
match whose title, address, source, signals or surrounding text fits it (grouped by artist), and confirm or reject the lot.

Local only: it listens on 127.0.0.1, it is a separate Flask app that app.py never imports, and it edits writing_crawl.db,
which is never deployed. Nothing reaches birdnest.db until you press Publish (or run `python writing.py publish`)."""
import re
import sqlite3
import sys

from flask import Flask, jsonify, request

import writing

FIELDS = ('any', 'title', 'url', 'source', 'signals', 'text')
GROUPS_PER_PAGE = 40
SNIPPET = 110  # characters of the piece shown each side of the name


def queue_rows(conn, birds):
    """Every match awaiting review, as dicts with the artist's name and a clue of the text around it."""
    names = {a: n for a, n in birds.execute('select artist_id, name from artist')}
    same = {}
    for a, n in names.items():
        same.setdefault(n.lower(), []).append(a)
    shown = {a: (f'{n} (id {a})' if len(same[n.lower()]) > 1 else n) for a, n in names.items()}
    out_ids, _ = writing.suppressed(conn)
    rows = conn.execute(
        "select m.item_id, m.artist_id, m.signals, m.score, i.title, coalesce(i.page_url, i.url) url, s.name source, "
        "coalesce(nullif(i.body_text, ''), i.excerpt, '') text from match m join item i using (item_id) "
        "join source s using (source_id) where m.status='review'").fetchall()
    # an artist's pile counts what was decided too, so confirming some of a pile doesn't sink the rest to the bottom of the page
    piles = dict(conn.execute("select artist_id, count(*) from match where status in ('review','confirmed','rejected') group by 1"))
    return [dict(r, name=shown.get(r['artist_id'], '?'), plain=names.get(r['artist_id'], ''), pile=piles.get(r['artist_id'], 0))
            for r in rows if r['item_id'] not in out_ids]


def snippet(text, name):
    text = ' '.join((text or '').split())
    at = text.lower().find(name.lower()) if name else -1
    if at < 0:
        return text[:2 * SNIPPET]
    start, end = max(0, at - SNIPPET), min(len(text), at + len(name) + SNIPPET)
    return ('…' if start else '') + text[start:end] + ('…' if end < len(text) else '')


def field_text(row, field):
    if field == 'any':
        return '\n'.join(str(row[f]) for f in ('title', 'url', 'source', 'signals', 'text'))
    return str(row[field])


def search(rows, pattern='', field='any', artist='', source=''):
    """Rows whose `field` matches the regular expression (case-insensitive), whose artist's name contains `artist` and whose
    source contains `source`. A pattern that isn't a regular expression raises re.error."""
    rx = re.compile(pattern, re.I) if pattern else None
    out = []
    for r in rows:
        if artist and artist.lower() not in r['name'].lower() or source and source.lower() not in r['source'].lower():
            continue
        if rx and not rx.search(field_text(r, field)):
            continue
        out.append(r)
    return out


def grouped(rows, by_left=False):
    """[{artist_id, name, count, rows}], the biggest piles first (by what was ever in review, decided or not, so the order
    holds still while you work), each best-scored first. by_left: by what's still unresolved instead."""
    by = {}
    for r in rows:
        by.setdefault(r['artist_id'], []).append(r)
    groups = [{'artist_id': a, 'name': rs[0]['name'], 'count': len(rs), 'pile': rs[0].get('pile', len(rs)), 'rows': sorted(rs, key=lambda r: -r['score'])}
              for a, rs in by.items()]
    groups.sort(key=lambda g: (-(g['count'] if by_left else g['pile']), g['name']))
    return groups


def decide(conn, pairs, status):
    """Confirm or reject [(item_id, artist_id)] that are still awaiting review. -> how many changed."""
    assert status in ('confirmed', 'rejected')
    n = 0
    for item_id, artist_id in pairs:
        n += conn.execute("update match set status=? where item_id=? and artist_id=? and status='review'",
                          (status, int(item_id), int(artist_id))).rowcount
    conn.commit()
    return n


def create_app(conn=None, birds=None):
    app = Flask(__name__)
    conn = conn or writing.connect()
    birds = birds or sqlite3.connect(writing.BIRDS_DB)

    @app.get('/')
    def index():
        return PAGE

    @app.get('/api/queue')
    def api_queue():
        field = request.args.get('field', 'any')
        if field not in FIELDS:
            field = 'any'
        try:
            rows = search(queue_rows(conn, birds), request.args.get('q', ''), field, request.args.get('artist', ''),
                          request.args.get('source', ''))
        except re.error as e:
            return jsonify(error=f'not a regular expression: {e}')
        groups = grouped(rows, request.args.get('sort') == 'left')
        blurbs = writing.describe_artists(birds, {g['artist_id'] for g in groups[:GROUPS_PER_PAGE]})
        shown = groups[:GROUPS_PER_PAGE]
        for g in shown:
            g['blurb'] = blurbs.get(g['artist_id'], '')
            for r in g['rows']:
                r['snippet'] = snippet(r.pop('text'), r['plain'])
        return jsonify(total=len(rows), artists=len(groups), groups=shown)

    @app.post('/api/decide')
    def api_decide():
        body = request.get_json(force=True)
        if body.get('status') not in ('confirmed', 'rejected'):
            return jsonify(error='status must be confirmed or rejected'), 400
        return jsonify(changed=decide(conn, body.get('pairs', []), body['status']))

    @app.post('/api/veto')
    def api_veto():
        writing.veto_artist(conn, int(request.get_json(force=True)['artist_id']))
        return jsonify(ok=True)

    @app.post('/api/publish')
    def api_publish():
        pieces, matches = writing.publish(conn)
        return jsonify(pieces=pieces, matches=matches)

    return app


def main(port=5055):
    print(f'Review queue at http://127.0.0.1:{port}/ (Ctrl-C to stop)')
    create_app().run(host='127.0.0.1', port=port, debug=False, threaded=False)  # one person, one sqlite connection


PAGE = r"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Review queue</title>
<style>
:root{--bg:#fafaf7;--fg:#222;--dim:#777;--line:#ddd;--card:#fff;--ok:#1d7a3a;--no:#a3302a;--hi:#fff2a8}
@media (prefers-color-scheme:dark){:root{--bg:#1b1b1a;--fg:#e8e8e4;--dim:#9a9a94;--line:#3a3a37;--card:#252523;--ok:#5cc07a;--no:#e07a72;--hi:#5c5320}}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,sans-serif}
header{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 16px;z-index:2}
header form{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
input,select,button{font:inherit;padding:4px 8px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--fg)}
input[name=q]{flex:1 1 280px;font-family:ui-monospace,monospace}
button{cursor:pointer}button.ok{border-color:var(--ok);color:var(--ok)}button.no{border-color:var(--no);color:var(--no)}
button:disabled{opacity:.4;cursor:default}
#status{padding:6px 16px;color:var(--dim)}#err{color:var(--no)}
main{padding:0 16px 80px;max-width:1100px}
.group{border:1px solid var(--line);background:var(--card);border-radius:8px;margin:12px 0}
.group h2{margin:0;padding:8px 12px;font-size:16px;display:flex;flex-wrap:wrap;gap:8px;align-items:center;border-bottom:1px solid var(--line)}
.group h2 .blurb{color:var(--dim);font-weight:400;font-size:13px;flex:1 1 200px}
.row{display:flex;gap:10px;padding:8px 12px;border-top:1px solid var(--line)}.row:first-of-type{border-top:0}
.row .t a{color:inherit;font-weight:600}.row .meta{color:var(--dim);font-size:12px}
.row .snip{font-size:13px;color:var(--dim)}mark{background:var(--hi);color:inherit}
</style>
<header><form id="f">
<input name="q" placeholder="regular expression, e.g. \bLincoln Center\b" autofocus>
<select name="field"><option value="any">anywhere</option><option>title</option><option>url</option><option>source</option><option>signals</option><option value="text">text</option></select>
<select name="sort"><option value="pile">biggest piles</option><option value="left">most still unresolved</option></select>
<input name="artist" placeholder="artist contains" size="14"><input name="source" placeholder="source contains" size="14">
<button>Show</button></form>
<div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap">
<button class="ok" id="yes">Confirm checked</button><button class="no" id="no">Reject checked</button>
<button id="all">Check all shown</button><button id="none">Uncheck all</button>
<button id="pub" style="margin-left:auto">Publish</button></div></header>
<div id="status"></div><main id="out"></main>
<script>
const $=s=>document.querySelector(s),out=$('#out'),f=$('#f');
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let rx=null;
function mark(s){s=esc(s);return rx?s.replace(rx,m=>'<mark>'+m+'</mark>'):s}
async function load(){
  const p=new URLSearchParams(new FormData(f));
  rx=null;try{if(f.q.value)rx=new RegExp(f.q.value,'gi')}catch(e){}
  const d=await (await fetch('/api/queue?'+p)).json();
  if(d.error){$('#status').innerHTML='<span id=err>'+esc(d.error)+'</span>';return}
  $('#status').textContent=d.total+' matches for '+d.artists+' artists'+(d.artists>d.groups.length?' (the '+d.groups.length+' biggest piles shown)':'');
  out.innerHTML=d.groups.map(g=>`<section class=group data-artist=${g.artist_id}><h2>
    <label><input type=checkbox class=gall> ${esc(g.name)}</label> <span>${g.count}${g.pile>g.count?' of '+g.pile:''}</span>
    <span class=blurb>${esc(g.blurb)}</span><button class=veto>Never on the name alone</button></h2>`+
    g.rows.map(r=>`<div class=row><input type=checkbox data-i=${r.item_id} data-a=${r.artist_id}><div>
      <div class=t><a href="${esc(r.url)}" target=_blank rel=noopener>${mark(r.title)}</a></div>
      <div class=meta>${mark(r.source)} · ${mark(r.signals)} · ${r.score.toFixed(2)} · <a href="${esc(r.url)}" target=_blank rel="noopener noreferrer">${mark(r.url)}</a></div>
      <div class=snip>${mark(r.snippet)}</div></div></div>`).join('')+'</section>').join('');
}
function checked(){return [...out.querySelectorAll('.row input:checked')].map(c=>[+c.dataset.i,+c.dataset.a])}
async function post(url,body){return (await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})).json()}
async function decide(status){const pairs=checked();if(!pairs.length)return;
  if(pairs.length>25&&!confirm(status+' '+pairs.length+' matches?'))return;
  await post('/api/decide',{pairs,status});load()}
f.onsubmit=e=>{e.preventDefault();load()};
$('#yes').onclick=()=>decide('confirmed');$('#no').onclick=()=>decide('rejected');
$('#all').onclick=()=>out.querySelectorAll('input[type=checkbox]').forEach(c=>c.checked=true);
$('#none').onclick=()=>out.querySelectorAll('input[type=checkbox]').forEach(c=>c.checked=false);
$('#pub').onclick=async()=>{const d=await post('/api/publish',{});$('#status').textContent='published '+d.pieces+' pieces / '+d.matches+' matches'};
out.onchange=e=>{if(e.target.classList.contains('gall'))e.target.closest('.group').querySelectorAll('.row input').forEach(c=>c.checked=e.target.checked)};
out.onclick=async e=>{
  const a=e.target.closest('a');if(a){e.preventDefault();window.open(a.href,'_blank','noopener,noreferrer');return}  // always a new tab
  if(!e.target.classList.contains('veto'))return;
  const g=e.target.closest('.group');if(!confirm('Never match '+g.querySelector('label').textContent.trim()+' on the name alone?'))return;
  await post('/api/veto',{artist_id:+g.dataset.artist});load()};
load();
</script></html>"""


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 5055)
