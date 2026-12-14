"""Static review page: one card per candidate, verdicts kept in localStorage, exportable as queue.jsonl."""
from __future__ import annotations

import html
import json
from pathlib import Path

PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Glitch Lab review: __TITLE__</title>
<style>
body{font:14px/1.45 system-ui,Segoe UI,sans-serif;margin:0;background:#f6f5f2;color:#222}
header{padding:16px 24px;background:#fff;border-bottom:1px solid #ddd;position:sticky;top:0;z-index:2}
h1{font-size:18px;margin:0 0 4px} .muted{color:#666} main{padding:16px 24px;display:grid;gap:16px}
.card{background:#fff;border:1px solid #ddd;border-radius:8px;padding:14px 16px}
.card h2{font-size:15px;margin:0 0 6px;font-family:Consolas,monospace}
.tag{display:inline-block;padding:1px 7px;border-radius:9px;background:#eee;margin-right:4px;font-size:12px}
.tag.warn{background:#fde8c8} .tag.bad{background:#f8d0d0} .tag.ok{background:#d6f0d6}
img{image-rendering:pixelated;max-width:100%;border:1px solid #ccc;margin-top:6px}
code{font:12px Consolas,monospace;background:#f1f1f1;padding:2px 4px;border-radius:3px;word-break:break-all}
.verdict button{margin-right:6px;padding:4px 10px;border:1px solid #bbb;background:#fafafa;border-radius:5px;cursor:pointer}
.verdict button.on{background:#333;color:#fff} details{margin-top:6px} table{border-collapse:collapse}
td{padding:1px 8px 1px 0;vertical-align:top} .filters label{margin-right:12px}
</style></head><body>
<header><h1>Glitch Lab review: __TITLE__</h1>
<div class="muted">__SUMMARY__</div>
<div class="filters" style="margin-top:6px">
<label><input type="checkbox" id="hideJunk"> hide junk</label>
<label>detector <select id="det"><option value="">all</option></select></label>
<button id="export">export queue.jsonl</button></div></header>
<main id="cards"></main>
<script>
const CARDS = __CARDS__;
const KEY = 'glitchlab:' + __RUNKEY__;
const verdicts = JSON.parse(localStorage.getItem(KEY) || '{}');
const sel = document.getElementById('det');
[...new Set(CARDS.map(c => c.detector))].forEach(d => sel.add(new Option(d, d)));
function esc(s){return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function render(){
  const hide = document.getElementById('hideJunk').checked, det = sel.value;
  const root = document.getElementById('cards'); root.innerHTML = '';
  for (const c of CARDS) {
    const v = verdicts[c.sig] || {};
    if (hide && v.verdict === 'junk') continue;
    if (det && c.detector !== det) continue;
    const dir = 'candidates/' + c.sig + '/';
    const el = document.createElement('div'); el.className = 'card';
    el.innerHTML = `<h2>${esc(c.sig)}</h2>
      <div><span class="tag">score ${c.score}</span><span class="tag">${c.hits} hits</span>
      <span class="tag">${esc(c.stage)}</span>
      ${c.setup_only ? '<span class="tag warn">setup-only (warp/poke)</span>' : '<span class="tag ok">faithful state</span>'}
      ${c.replay_ok ? '<span class="tag ok">replays identically</span>' : '<span class="tag bad">replay differs</span>'}
      ${c.flags.map(f => '<span class="tag">' + esc(f) + '</span>').join('')}</div>
      <p>${esc(c.info)} at frame ${c.event_frame}, cell ${esc(c.event_cell)}. Ends at ${esc(c.end)};
      baseline ends at ${esc(c.baseline.end)} (min y ${c.baseline.min_y} vs ${c.min_y}).</p>
      <img src="${dir}strip.png" alt="screenshots around the event" onerror="this.remove()">
      <img src="${dir}overview.png" alt="whole trial" onerror="this.remove()">
      <table>
      <tr><td>replay</td><td><code>${esc(c.replay_cmd)}</code></td></tr>
      <tr><td>load glitch</td><td><code>${esc(c.load_cmd)}</code></td></tr>
      <tr><td>lab</td><td><code>${esc(c.lab_replay)}</code></td></tr>
      <tr><td>files</td><td><a href="${dir}input.txt">input.txt</a> · <a href="${dir}ram.csv">ram.csv</a> ·
        <a href="${dir}card.json">card.json</a> · <a href="${dir}at_event.state">at_event.state</a> ·
        <a href="${dir}setup.state">setup.state</a></td></tr></table>
      <details><summary>all events</summary><pre>${esc(JSON.stringify(c.events, null, 1))}</pre></details>
      <div class="verdict" style="margin-top:8px">${['real','needs-work','junk'].map(x =>
        `<button data-v="${x}" class="${v.verdict===x?'on':''}">${x}</button>`).join('')}
        <input placeholder="note" value="${esc(v.note||'')}" style="width:50%"></div>`;
    el.querySelectorAll('button').forEach(b => b.onclick = () => {
      verdicts[c.sig] = Object.assign(verdicts[c.sig] || {}, {verdict: b.dataset.v, t: new Date().toISOString()});
      localStorage.setItem(KEY, JSON.stringify(verdicts)); render(); });
    el.querySelector('input[placeholder=note]').onchange = e => {
      verdicts[c.sig] = Object.assign(verdicts[c.sig] || {}, {note: e.target.value});
      localStorage.setItem(KEY, JSON.stringify(verdicts)); };
    root.appendChild(el);
  }
}
document.getElementById('hideJunk').onchange = render; sel.onchange = render;
document.getElementById('export').onclick = () => {
  const lines = CARDS.filter(c => verdicts[c.sig]).map(c => JSON.stringify({sig: c.sig, campaign: c.campaign,
    detector: c.detector, ...verdicts[c.sig]}));
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([lines.join('\n') + '\n'], {type: 'application/jsonl'}));
  a.download = 'queue.jsonl'; a.click(); };
render();
</script></body></html>
"""


def write(run_dir) -> Path:
    run_dir = Path(run_dir)
    cards = []
    for cj in sorted(run_dir.glob('candidates/*/card.json')):
        cards.append(json.loads(cj.read_text()))
    cards.sort(key=lambda c: (-c['score'], -c['hits']))
    summ = {}
    if (run_dir / 'summary.json').exists():
        summ = json.loads((run_dir / 'summary.json').read_text())
    text = ('%s trials, %s/h on %s workers, stopped: %s. Stage %s. %d candidates. Detector hits: %s'
            % (summ.get('trials', '?'), summ.get('trials_per_hour', '?'), summ.get('workers', '?'),
               summ.get('stopped', '?'), summ.get('stage', '?'), len(cards),
               ', '.join('%s %d' % kv for kv in sorted(summ.get('detector_hits', {}).items()))))
    page = (PAGE.replace('__TITLE__', html.escape(run_dir.name)).replace('__SUMMARY__', html.escape(text))
            .replace('__CARDS__', json.dumps(cards).replace('</', '<\\/'))
            .replace('__RUNKEY__', json.dumps(run_dir.name)))
    idx = run_dir / 'index.html'
    idx.write_text(page, encoding='utf-8')
    return idx
