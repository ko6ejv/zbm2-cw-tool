// ZBM2 CW Tool - Stream Deck plugin.
// Talks to the running CW Tool on this PC (http://127.0.0.1:8737, see control.py) and to the
// Stream Deck app (WebSocket). Keys are drawn live: big text, the app's own colours, ON AIR in red.
'use strict';
const WebSocket = require('ws');

const BASE = 'http://127.0.0.1:8737';
const P = 'com.zbm2.cwtool.';

// action -> what pressing it does, and how the key is drawn
const KEYS = {
  send:    { req: () => ({ do: 'send' }), draw: (s) => key(s, ['SEND', short(s.next) || 'F1'], 'acc') },
  stop:    { req: () => ({ do: 'stop' }), draw: (s) => key(s, ['STOP'], 'tx') },
  cq:      { req: () => ({ do: 'macro', kind: 'cq' }), draw: (s) => key(s, ['CQ', 'call all']) },
  answer:  { req: () => ({ do: 'macro', kind: 'answer' }), draw: (s) => key(s, ['ANSWER', s.call || '']) },
  report:  { req: () => ({ do: 'macro', kind: 'report' }), draw: (s) => key(s, ['REPORT', 'RST']) },
  '73':    { req: () => ({ do: 'macro', kind: '73' }), draw: (s) => key(s, ['73', 'bye']) },
  agn:     { req: () => ({ do: 'macro', kind: 'agn' }), draw: (s) => key(s, ['AGN?', 'repeat']) },
  qrs:     { req: () => ({ do: 'macro', kind: 'qrs' }), draw: (s) => key(s, ['QRS', 'slower']) },
  mycall:  { req: () => ({ do: 'macro', kind: 'call' }), draw: (s) => key(s, ['MY', 'CALL']) },
  log:     { req: () => ({ do: 'log' }), draw: (s) => key(s, ['LOG', s.call || 'it']) },
  new:     { req: () => ({ do: 'new' }), draw: (s) => key(s, ['NEW', 'contact']) },
  tune:    { req: (st) => ({ do: 'tune', hz: Number(st.hz || 100) }),
             draw: (s, st) => key(s, [(Number(st.hz || 100) > 0 ? '+' : '') + stepText(st.hz || 100), 'TUNE']) },
  band:    { req: (st) => ({ do: 'band', band: st.dir === 'down' ? 'DOWN' : 'UP' }),
             draw: (s, st) => key(s, [s.band || 'BAND', st.dir === 'down' ? 'band DN' : 'band UP']) },
  listen:  { req: () => ({ do: 'listen' }), draw: (s) => key(s, ['HEAR', s.listen ? 'ON' : 'MUTED'], s.listen ? 'acc' : '') },
  openfreq:{ req: () => ({ do: 'open_freq' }), draw: (s) => key(s, ['CLEAR', 'FREQ']) },
  match:   { req: () => ({ do: 'match' }), draw: (s) => key(s, ['MATCH', s.match ? 'ON' : 'OFF'], s.match ? 'acc' : '') },
  status:  { req: () => ({ do: 'focus' }),
             draw: (s) => s.on_air ? key(s, ['ON AIR', s.call || ''], 'tx')
                                   : key(s, [mhz(s), s.call || s.band || 'listening'], '', true) },
};

// ---------------- drawing ----------------
function esc(t) { return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
function short(t) { t = String(t || '').trim(); return t.length > 9 ? t.slice(0, 8) + '…' : t; }
function stepText(hz) { hz = Math.abs(Number(hz)); return hz >= 1000 ? (hz / 1000) + 'k' : String(hz); }
function mhz(s) { return s.freq ? (s.freq / 1e6).toFixed(3) : '--'; }

const OFF = { theme: { BG: '#000000', FG: '#8a5a00', DIM: '#5a3a00', ACC: '#8a5a00', TX: '#ff3c00', PANEL: '#140b00' } };

function key(s, lines, fill, freqBig) {
  const th = (s && s.theme) || OFF.theme;
  const bg = fill === 'acc' ? th.ACC : fill === 'tx' ? th.TX : th.BG;
  const fg = fill ? th.BG : th.FG;
  const sub = fill ? th.BG : th.DIM;
  const [a, b] = [String(lines[0] || ''), String(lines[1] || '')];
  // biggest text that fits a 144 px key (big for poor eyesight)
  const size = (t, max) => Math.min(max, Math.floor(124 / Math.max(1, t.length * 0.8)));
  const sa = size(a, freqBig ? 40 : 52), sb = size(b, 28);
  // never spill off the key, whatever font Stream Deck has: squeeze to 124 px when it might
  const fit = (t, sz) => t.length * sz * 0.72 > 120 ? ' textLength="124" lengthAdjust="spacingAndGlyphs"' : '';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">` +
    `<rect width="144" height="144" rx="14" fill="${bg}"/>` +
    `<rect x="4" y="4" width="136" height="136" rx="12" fill="none" stroke="${th.ACC}" stroke-width="4"/>` +
    `<text x="72" y="${b ? 70 : 88}" font-family="Arial Black, Arial, sans-serif" font-weight="900" ` +
    `font-size="${sa}" fill="${fg}" text-anchor="middle"${fit(a, sa)}>${esc(a)}</text>` +
    (b ? `<text x="72" y="114" font-family="Arial, sans-serif" font-weight="700" font-size="${sb}" ` +
         `fill="${sub}" text-anchor="middle"${fit(b, sb)}>${esc(b)}</text>` : '') + `</svg>`;
  return 'data:image/svg+xml;charset=utf8,' + encodeURIComponent(svg);
}

// ---------------- talking to the CW Tool ----------------
async function getState() {
  try {
    const r = await fetch(BASE + '/state', { headers: { 'X-ZBM2': '1' }, signal: AbortSignal.timeout(800) });
    return r.ok ? await r.json() : null;
  } catch (e) { return null; }
}
async function act(body) {
  try {
    const r = await fetch(BASE + '/action', {
      method: 'POST', headers: { 'X-ZBM2': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify(body), signal: AbortSignal.timeout(1500) });
    return r.ok;
  } catch (e) { return false; }
}

// ---------------- talking to Stream Deck ----------------
const args = {};
for (let i = 2; i < process.argv.length - 1; i++) if (process.argv[i].startsWith('-')) args[process.argv[i].slice(1)] = process.argv[i + 1];
const ws = new WebSocket('ws://127.0.0.1:' + args.port);
const ctx = new Map();      // context -> { name, settings, encoder }
let state = null, lastDrawn = new Map(), dialStep = new Map();
const send = (o) => ws.readyState === 1 && ws.send(JSON.stringify(o));

// Stream Deck +: the four dial screens make ONE 800x100 live QSO display; each dial shows its quarter.
function strip(s, col, label) {
  const th = (s && s.theme) || OFF.theme;
  const air = s && s.on_air;
  const head = !s ? 'ZBM2 CW TOOL' : `${air ? 'ON AIR' : 'QSO'} | ${s.state ? String(s.state).replace(/_/g, ' ').toUpperCase() : 'LISTENING'}` +
               (s.call ? ' | ' + s.call : '') + (s.rx_wpm && s.rx_wpm !== '--' ? ` | ${s.rx_wpm} WPM` : '');
  const right = s ? `${mhz(s)} MHz` : '';
  const big = !s ? 'not running - start the CW Tool' : (air ? (s.tx_line || '') : (s.line || '')) || 'listening...';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100" viewBox="${col * 200} 0 200 100">` +
    `<rect x="0" y="0" width="800" height="100" fill="${air ? th.TX : th.BG}"/>` +
    `<rect x="3" y="3" width="794" height="94" rx="8" fill="none" stroke="${th.ACC}" stroke-width="3"/>` +
    `<text x="14" y="24" font-family="Arial, sans-serif" font-weight="700" font-size="17" fill="${air ? th.BG : th.DIM}">${esc(head)}</text>` +
    `<text x="786" y="24" font-family="Arial, sans-serif" font-weight="700" font-size="17" fill="${air ? th.BG : th.DIM}" text-anchor="end">${esc(right)}</text>` +
    `<text x="14" y="62" font-family="Consolas, Menlo, monospace" font-weight="700" font-size="30" fill="${air ? th.BG : th.FG}">${esc(big.slice(-44))}</text>` +
    `<text x="${col * 200 + 100}" y="90" font-family="Arial, sans-serif" font-weight="700" font-size="15" fill="${air ? th.BG : th.ACC}" text-anchor="middle">${esc(label)}</text>` +
    `</svg>`;
  return 'data:image/svg+xml;charset=utf8,' + encodeURIComponent(svg);
}

function dialLabel(k, c) {
  if (k.name === 'wpmdial') return state ? `SPEED ${state.tx_wpm}${state.match ? ' (match)' : ''}` : 'SPEED';
  if (k.name === 'tunedial') return `TUNE ${stepText(dialStep.get(c) || 100)} Hz`;
  if (k.name === 'banddial') return state ? `BAND ${state.band || '?'}` : 'BAND';
  if (k.name === 'voldial') return state ? `HEAR ${state.listen ? state.volume + '%' : 'MUTED'}` : 'HEAR';
  return '';
}

function draw(c, force) {
  const k = ctx.get(c);
  if (!k) return;
  if (k.encoder) {
    const img = strip(state, Math.max(0, Math.min(3, k.col || 0)), dialLabel(k, c));
    if (force || lastDrawn.get(c) !== img) {
      lastDrawn.set(c, img);
      send({ event: 'setFeedback', context: c, payload: { canvas: img } });
    }
    return;
  }
  const spec = KEYS[k.name];
  if (!spec) return;
  const img = state ? spec.draw(state, k.settings || {}) : key(null, ['CW TOOL', 'not running']);
  if (force || lastDrawn.get(c) !== img) {
    lastDrawn.set(c, img);
    send({ event: 'setImage', context: c, payload: { image: img, target: 0 } });
    send({ event: 'setTitle', context: c, payload: { title: '', target: 0 } });
  }
}
function drawAll(force) { for (const c of ctx.keys()) draw(c, force); }

ws.on('open', () => send({ event: args.registerEvent, uuid: args.pluginUUID }));
ws.on('message', async (raw) => {
  let m; try { m = JSON.parse(raw); } catch (e) { return; }
  const name = (m.action || '').replace(P, '');
  const c = m.context;
  switch (m.event) {
    case 'willAppear':
      ctx.set(c, { name, settings: (m.payload && m.payload.settings) || {},
                   encoder: m.payload && m.payload.controller === 'Encoder',
                   col: (m.payload && m.payload.coordinates && m.payload.coordinates.column) || 0 });
      draw(c, true); break;
    case 'willDisappear': ctx.delete(c); lastDrawn.delete(c); break;
    case 'didReceiveSettings':
      if (ctx.has(c)) { ctx.get(c).settings = m.payload.settings || {}; draw(c, true); } break;
    case 'keyDown': {
      const spec = KEYS[name];
      if (!spec) break;
      const ok = await act(spec.req((ctx.get(c) || {}).settings || {}));
      if (!ok) send({ event: 'showAlert', context: c });
      setTimeout(poll, 120); break;
    }
    case 'dialRotate': {
      const t = (m.payload && m.payload.ticks) || 0;
      const ok = name === 'wpmdial' ? await act({ do: 'wpm', step: t })
        : name === 'banddial' ? await act({ do: 'band', band: t > 0 ? 'UP' : 'DOWN' })
        : name === 'voldial' ? await act({ do: 'volume', step: t })
        : await act({ do: 'tune', hz: t * (dialStep.get(c) || 100) });
      if (!ok) send({ event: 'showAlert', context: c });
      setTimeout(poll, 150); break;
    }
    case 'dialDown': case 'touchTap':
      if (name === 'tunedial') {
        const order = [10, 100, 1000];
        dialStep.set(c, order[(order.indexOf(dialStep.get(c) || 100) + 1) % order.length]);
        draw(c, true);
      } else if (name === 'wpmdial') { await act({ do: 'match' }); setTimeout(poll, 150); }
      else if (name === 'banddial') { await act({ do: 'open_freq' }); setTimeout(poll, 150); }
      else if (name === 'voldial') { await act({ do: 'listen' }); setTimeout(poll, 150); }
      break;
  }
});
ws.on('close', () => process.exit(0));

async function poll() {
  if (!ctx.size) return;
  const s = await getState();
  const changed = JSON.stringify(s) !== JSON.stringify(state);
  state = s;
  if (changed) drawAll(false);
}
setInterval(poll, 400);
