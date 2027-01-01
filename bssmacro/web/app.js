/* The page that shows what the macro does. The same files serve two places:
   http://localhost:8765 on the PC itself, and the website in site/ for any other device,
   where a passcode says whose macro to show: typed in, or behind the # in the address. */
'use strict';
const $ = (id) => document.getElementById(id);
const DEMO = typeof demo === 'function' && (window.DEMO || location.hash === '#demo');
const plain = (text) => text.toUpperCase().replace(/[^0-9A-Z]/g, '');
const CODE = !DEMO && plain(location.hash).length === 8 ? plain(location.hash) : '';
const LOCAL = !DEMO && !CODE && !location.pathname.startsWith('/watch') && /^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(location.hostname);
const KEY = new URLSearchParams(location.search).get('key');
const EVERY = 5000, AWAY = 100;         // ms between looks; s without news before we say so
const PATIENCE = 6000;                  // ms the macro gets to answer before we show what it left behind
const PING = 20000;                     // ms between signs that we still look (site/src/index.js)
const KINDS = [['g', 'Gathering'], ['h', 'Making honey'], ['o', 'Everything else'], ['p', 'Paused']];
const NECTAR = {comforting: '#6DB9EA', motivating: '#B295FF', satisfying: '#F4A9C6', refreshing: '#6FD18F', invigorating: '#F47A68'};
let doc = null, skew = 0, picked = null, shot = '', shotAt = 0, failed = false, table = false;

/* ---------------------------------------------------------------- small helpers */
function h(tag, props = {}, ...kids) {
  const svg = /^(svg|g|rect|path|line|text|use|defs|symbol|circle|title|polygon)$/.test(tag);
  const el = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'style' && typeof v === 'object') for (const [p, x] of Object.entries(v)) el.style.setProperty(p, x);
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(9).filter((x) => x != null && x !== false));
  return el;
}
const wide = () => $('wide').clientWidth;   // of what's in a band
const now = () => Date.now() / 1000 - skew;
const nice = (s) => s.replace(/(^|[\s-])(\w)/g, (m) => m.toUpperCase());
const first = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
function short(n) {                     // as the game writes it: 72.4B
  if (n == null) return '–';
  const units = [[1e18, 'Qn'], [1e15, 'Qd'], [1e12, 'T'], [1e9, 'B'], [1e6, 'M'], [1e3, 'K']];
  for (const [size, unit] of units) if (n >= size * 0.9995) {
    const x = n / size;
    return (x >= 99.95 ? Math.round(x) : x >= 9.995 ? x.toFixed(1) : x.toFixed(2)).toString().replace(/\.0+$/, '') + unit;
  }
  return Math.round(n).toLocaleString();
}
function span(s) {
  const m = Math.max(0, Math.round(s / 60));
  return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m`;
}
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'});
const hourName = (t) => new Date(t * 1000).toLocaleTimeString([], {hour: 'numeric'}).replace(/\s/, '\u00a0');
function dayName(t) {
  const day = (x) => new Date(x * 1000).setHours(0, 0, 0, 0);
  const days = Math.round((day(now()) - day(t)) / 864e5);
  return days === 0 ? 'Today' : days === 1 ? 'Yesterday' : new Date(t * 1000).toLocaleDateString([], {weekday: 'long'});
}
const sum = (list) => list.reduce((a, b) => a + (b || 0), 0);
const active = (secs) => sum(['g', 'h', 'o'].map((k) => secs[k]));
function ceiling(n) {                       // a round number at or above n, for an axis
  if (!n) return 1;
  const p = 10 ** Math.floor(Math.log10(n));
  return [1, 1.5, 2, 3, 4, 5, 8, 10].map((x) => x * p).find((x) => x >= n * 0.999);
}
const hourWithNothing = (t) => ({t, honey: Array(60).fill(0), bag: Array(60).fill(null), did: ' '.repeat(60), seen: '.'.repeat(60), secs: {}, fields: {}, counts: {}, buffs: {}, none: true});

/* A part of the page is only drawn again when what it shows changed, and never while
   somebody points at it. */
const parts = new Map();
function part(name, shows, draw) {
  const key = JSON.stringify(shows);
  let box = parts.get(name);
  if (!box) parts.set(name, box = {el: h('section', {id: name}), key: null});
  if (box.key !== key && !(box.key && box.el.querySelector('.plotbox:hover'))) {
    const focus = box.el.contains(document.activeElement) ? document.activeElement.id : '';
    box.key = key;
    const {cls, kids} = draw();
    box.el.className = cls;
    box.el.replaceChildren(...[kids].flat(9).filter(Boolean));
    if (focus) $(focus)?.focus({preventScroll: true});
  }
  return box.el;
}
/* The page is a stack of bands, each with its own scenery, like the download page. They stay
   while the parts in them come and go, so nothing in the scenery starts over. */
const bands = new Map();
const fill = (el, kids) => { if (kids.length !== el.childElementCount || kids.some((kid, i) => el.children[i] !== kid)) el.replaceChildren(...kids); };
function band(name, kids) {
  const shown = kids.filter(Boolean);
  if (!shown.length) return null;
  if (!bands.has(name)) bands.set(name, h('div', {class: `band ${name}`}, SCENERY[name]?.(), h('div', {class: 'in'})));
  fill(bands.get(name).lastElementChild, shown);
  return bands.get(name);
}
const back = (...kids) => h('div', {class: 'bg', 'aria-hidden': 'true'}, kids);
const coin = (name, x, y, w, t) => h('div', {class: 'coin', style: {left: `${x}%`, top: `${y}%`, '--w': `clamp(34px,${w / 14.4}vw,${w * 1.3}px)`, '--t': `${t}s`}}, h('b', {}, [0, 1].map(() => h('img', {src: `game/token_${name}.png`, alt: ''}))));
const cloud = (x, y, k, t) => h('i', {class: 'cloud', style: {left: `${x}%`, top: `${y}%`, '--k': k, '--t': `${t}s`}});
const drip = () => {                    // the honey's lower edge: drops of these widths and lengths
  let d = 'M0 0V22';
  for (const [x, w, y] of [[70, 46, 78], [205, 30, 119], [330, 58, 90], [505, 34, 126], [660, 50, 74], [800, 26, 108], [935, 60, 98], [1105, 34, 122], [1245, 48, 78], [1375, 30, 110]]) {
    const r = w / 2;
    d += `H${x - r - 16}Q${x - r} 22 ${x - r} 40V${y - r}A${r} ${r} 0 0 0 ${x + r} ${y - r}V40Q${x + r} 22 ${x + r + 16} 22`;
  }
  return h('svg', {class: 'drip', viewBox: '0 0 1440 131', preserveAspectRatio: 'xMidYMin slice', 'aria-hidden': 'true'}, h('path', {d: `${d}H1440V0Z`}));
};
const SCENERY = {
  top: () => [back(h('i', {class: 'wax'}), h('i', {class: 'lit'}), h('i', {class: 'lit'}), Array.from({length: 14}, (_, i) => h('i', {class: 'speck', style: {left: `${i * 37 % 100}%`, top: `${i * 61 % 97}%`, '--t': `${9 + i * 5 % 11}s`, '--z': .5 + i * 7 % 10 / 10}}))),
    h('div', {class: 'coins', 'aria-hidden': 'true'}, coin('honey', 41.5, 17, 66, 9), coin('focus', 94, 76, 84, 13), coin('token_link', 44, 88, 58, 11), coin('melody', 1.2, 84, 44, 10))],
  sky: () => [back(cloud(62, 9, .8, 70), cloud(86, 30, 1, 55), cloud(-5, 42, .7, 80), h('i', {class: 'land'})), drip()],
  leaf: () => back(h('i', {class: 'bloom'}), h('i', {class: 'dusk'})),
  reports: () => back(h('i', {class: 'wax'})),
};

/* ------------------------------------------------------------------- live status */
function stateNow() {
  const quiet = now() - doc.at;
  if (quiet > AWAY) return ['away', `Last heard from ${dayName(doc.at).toLowerCase()} at ${clock(doc.at)}`];
  if (doc.state === 'stopped') return ['stopped', 'Stopped'];
  const ran = doc.session ? span(now() - doc.session.started) : '';
  return doc.state === 'paused' ? ['paused', 'Paused'] : ['running', ran ? `Running for ${ran}` : 'Running'];
}
const waiting = () => Boolean(line) && now() - doc.at > AWAY && Date.now() - opened < PATIENCE;
function showState() {
  const [cls, text] = failed ? ['away', 'No connection. Trying again'] : doc && !waiting() ? stateNow() : ['', 'Waiting for the macro'];
  $('state').className = cls;
  if ($('state').lastElementChild.textContent !== text) $('state').lastElementChild.textContent = text;
  if ($('pause')) $('pause').textContent = doc?.state === 'paused' ? 'Go on' : 'Pause';
}

function bagComb(share) {               // the backpack as honeycomb, like in the macro's window
  const n = 48, on = Math.round(share * n), cells = [];
  for (let i = 0; i < n; i++) {
    const col = Math.floor(i / 2), low = i % 2;
    cells.push(h('use', {href: '#cell', x: col * 16 + low * 8, y: low * 14, class: i < on ? 'on' : null}));
  }
  return h('svg', {class: 'bagcomb', viewBox: '0 0 392 33', 'aria-hidden': 'true'},
    h('defs', {}, h('symbol', {id: 'cell', overflow: 'visible'}, h('polygon', {points: '7.5,0 15,4.3 15,13 7.5,17.3 0,13 0,4.3'}))), cells);
}
/* Pictures of the game itself (game/, cut by tools/game_pictures.py). */
const FIELDS = ['Sunflower', 'Dandelion', 'Mushroom', 'Clover', 'Blue Flower', 'Bamboo', 'Spider', 'Strawberry', 'Pineapple', 'Stump', 'Cactus', 'Pumpkin', 'Pine Tree', 'Rose', 'Mountain Top', 'Pepper', 'Coconut'];
const file = (name) => name.toLowerCase().replace(/[ -]/g, '_');
const FACES = {'bomb combo': 'bomb', 'balloon aura': 'balloon', 'balloon blessing': 'balloon', 'inflate balloons': 'balloon', 'precise mark': 'target_practice', precision: 'target_practice',
  'token link': 'token_link', ...Object.fromEntries(['honey', 'haste', 'focus', 'melody', 'baby love', 'bear morph', 'blue boost', 'red boost', 'white boost', 'bomb', 'inspire', 'target practice', 'treat', 'pollen mark', 'honey mark', 'flame'].map((k) => [k, file(k)]))};
const ITEMS = [[/glue/, 'glue'], [/blueberry/, 'blueberry'], [/strawberry/, 'strawberry'], [/coconut/, 'coconut'], [/treat/, 'treat'], [/ant pass/, 'ant_pass'], [/honey (disp|storm)|honeystorm|times honey/, 'token_honey'],
  [/planter/, 'planter_blue_clay'], [/bugs|beetle/, 'beetle_s'], [/snail|crab|chick/, 'snail_s'], [/vicious|stinger/, 'stinger'], [/quest|bear/, 'token_bear_morph'], [/booster/, 'field_dice'], [/memory/, 'memory_s'], [/trips? to a field/, 'cannon_s'],
  [/wreath|stocking|samovar|feast|snow|candle|gingerbread|lid art/, 'snowflake'], [/clock/, 'clock_s'], [/dispenser/, 'ticket']];
const PLANTERS = ['paper', 'plastic', 'candy', 'red_clay', 'blue_clay', 'tacky', 'pesticide', 'heat-treated', 'hydroponic', 'petal', 'planter_of_plenty', 'ticket'];
const pic = (name, cls = 'pic', also = '') => h('img', {class: `${cls} ${also}`.trim(), src: `game/${name}${/_s$/.test(name) || cls === 'shot' ? '.jpg' : '.png'}`, alt: '', loading: 'lazy', decoding: 'async'});
const fieldPic = (name) => FIELDS.includes(name) ? pic(`${file(name)}_s`) : h('i', {class: 'pic none'});
const facePic = (name) => FACES[name.toLowerCase()] ? pic(`token_${FACES[name.toLowerCase()]}`) : name.toLowerCase() === 'coconut' ? pic('coconut') : h('i', {class: 'pic none'});
const itemPic = (name) => { const hit = ITEMS.find(([re]) => re.test(name.toLowerCase())); return hit ? pic(hit[1]) : h('i', {class: 'pic none'}); };
function scene() {                      // which place to show while there's no picture from the PC
  const where = doc.where || '', going = `${doc.doing} ${where}`.toLowerCase();
  if (FIELDS.includes(where)) return file(where);
  if (/honey$|balloon|hive/.test(going)) return 'hive';
  if (/snail|crab|chick|king beetle|tunnel bear|boss/.test(going)) return 'snail';
  if (/beetle|ladybug|spider|mantis|scorpion|werewolf|bug/.test(going)) return 'beetle';
  if (/going home|cannon/.test(going)) return 'cannon';
  if (/dispenser|clock|booster|memory|shrine/.test(going)) return 'dispenser';
  return FIELDS.includes((doc.round || [])[0]) ? file(doc.round[0]) : 'hive';
}
function cell(name, props = {}, ...kids) {   // a block of honeycomb with a picture set into it
  return h('div', {...props, class: `cell ${props.class || ''}`.trim()}, h('u'), name && pic(name, /_s$|^token_/.test(name) ? 'pic' : 'shot'), kids);
}
const AROUND = [[1, 0], [-1, 0], [0, 1], [1, -1], [0, -1], [-1, 1]];
function comb(middle) {                 // that picture, with others around it
  const others = [...(doc?.round || []).filter((f) => FIELDS.includes(f)).map(file), 'pine_tree', 'hive', 'stump', 'cannon', 'spider', 'sunflower', 'pepper'];
  const around = [...new Set(others)].filter((name) => name !== middle).slice(0, 6);
  return h('div', {class: 'comb', 'aria-hidden': 'true'}, [middle, ...around].map((name, i) => {
    const [q, r] = i ? AROUND[i - 1] : [0, 0];
    return cell(name, {class: `${i ? '' : 'mid '}${name}`, style: {'--q': q, '--r': r, '--i': i}});
  }));
}
function say() {                        // what it does, as the headline
  const [cls] = stateNow(), live = cls === 'running' || cls === 'paused';
  const [small, big, more] = live ? [cls === 'paused' ? 'Paused' : doc.doing, doc.where || doc.doing] : cls === 'away' ? ['', 'Out of touch', 'The PC is off, asleep or offline.'] : ['', 'Not running', 'Press Start on the PC.'];
  return part('say', [small, big, more], () => ({cls: 'say', kids: [small && h('p', {class: 'lead'}, small), h('h2', {class: big.length > 16 ? 'long' : null}, big), more && h('p', {class: 'lead'}, more),
    DEMO && h('p', {class: 'sample'}, 'Sample numbers, to show what the page looks like')]}));
}
function gameNow() {                      // the game now, or a picture of where it is
  const [cls] = stateNow(), live = cls === 'running' || cls === 'paused';
  const fresh = shot && live, place = live || cls === 'stopped' ? scene() : 'hive';
  return part('screen', [cls, fresh ? shot : place, fresh && doc.picture, doc.round], () => ({cls: `screen ${cls}`, kids: fresh
    ? h('button', {class: 'look', id: 'look', onclick: enlarge, 'aria-label': 'Show the picture larger'}, h('img', {class: 'shot', src: shot, alt: 'What the game looks like now'}),
      h('span', {class: 'live'}, h('b', {}, h('i'), 'Live'), clock(doc.picture)))
    : comb(place)}));
}
function bag() {
  const [cls] = stateNow();
  if (doc.bag == null || cls === 'away' || cls === 'stopped') return null;
  return part('bag', [doc.bag, doc.bag_limit], () => ({cls: 'bag', kids: [
    h('p', {}, h('b', {}, 'Backpack'), h('b', {class: 'big'}, `${doc.bag}%`), doc.bag_limit ? h('span', {}, `goes home at ${doc.bag_limit}%`) : null), bagComb(doc.bag / 100)]}));
}
function enlarge() {
  const sheet = $('sheet');
  sheet.className = 'wide';
  sheet.replaceChildren(h('button', {onclick: () => sheet.close(), style: {width: '100%', padding: 0, border: 0}, 'aria-label': 'Close'}, h('img', {src: shot, alt: 'What the game looks like now'})));
  sheet.showModal();
}

function keys() {
  const s = doc.session;
  if (!s) return null;
  const ran = active(s.secs), rate = ran > 300 ? s.honey / ran * 3600 : null;
  const items = [
    ['Honey an hour', short(rate), rate == null ? 'after five minutes' : 'on average since Start', 'token_haste'],
    ['Honey this run', short(s.honey), `started ${clock(s.started)}`, 'token_honey'],
    ['Honey you have', short(doc.honey), doc.honey == null ? 'not read yet' : doc.honey.toLocaleString(), 'hive'],
    ['Time in fields', span(s.secs.g || 0), ran ? `${Math.round((s.secs.g || 0) / ran * 100)}% of ${span(ran)}` : '', FIELDS.includes((doc.round || [])[0]) ? file(doc.round[0]) : 'sunflower'],
  ];
  return part('keys', items, () => ({cls: 'keys', kids: items.map(([name, value, sub, face]) => h('div', {}, cell(face), h('div', {}, h('p', {}, name), h('b', {class: 'big'}, value), h('small', {}, sub))))}));
}

/* ------------------------------------------------------------------ hour by hour */
function lastHours() {                  // every hour up to now, also those without the macro
  const known = new Map(doc.hours.map((x) => [x.t, x])), list = [];
  if (!doc.hours.length) return list;
  const newest = doc.hours[doc.hours.length - 1].t, start = doc.hours[0].t;
  const end = Math.max(newest, newest + Math.floor((now() - newest) / 3600) * 3600);
  for (let t = Math.max(start, end - 47 * 3600); t <= end; t += 3600) list.push(known.get(t) || hourWithNothing(t));
  while (list.length < 12) list.unshift(hourWithNothing(list[0].t - 3600));
  return list;
}
function hoursChart(list) {
  const W = Math.max(280, wide());
  const shown = list.slice(-Math.min(list.length, W < 520 ? 12 : W < 800 ? 24 : 36));
  const H = W < 520 ? 200 : 260, foot = 30, head = 26, slot = W / shown.length, bar = Math.min(44, slot * .66);
  const most = Math.max(...shown.map((x) => sum(x.honey)), 1);
  const every = Math.ceil(shown.length * 52 / W);
  return h('svg', {class: 'plot', height: H, viewBox: `0 0 ${W} ${H}`, role: 'group', 'aria-label': 'Honey made in each hour'},
    h('line', {x1: 0, x2: W, y1: H - foot, y2: H - foot, stroke: 'var(--edge)'}),
    shown.map((x, i) => {
      const made = sum(x.honey), tall = made / most * (H - foot - head), on = x.t === picked, mid = slot * (i + .5);
      const name = `${hourName(x.t)}, ${x.none ? 'not running' : short(made) + ' honey'}`;
      return h('g', {id: `hour-${x.t}`, class: `hourbar${on ? ' on' : ''}`, tabindex: x.none ? null : 0, role: 'button', 'aria-pressed': String(on), 'aria-label': name,
        onclick: () => x.none || choose(x.t), onkeydown: (e) => {
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose(x.t); }
          if (e.key === 'ArrowLeft') step(-1);
          if (e.key === 'ArrowRight') step(1);
        }},
        h('title', {}, name),
        h('rect', {class: 'hit', x: slot * i, y: 0, width: slot, height: H, rx: 8}),
        tall > 0 && h('path', {class: 'bar', d: rounded(mid - bar / 2, H - foot - Math.max(tall, 2), bar, Math.max(tall, 2), 7)}),
        on && h('text', {x: Math.min(W - 24, Math.max(24, mid)), y: 15, 'text-anchor': 'middle', style: {'paint-order': 'stroke', stroke: 'var(--paper)', 'stroke-width': '5px'}}, short(made)),
        (shown.length - 1 - i) % every === 0 && h('text', {x: mid, y: H - 7, 'text-anchor': i === 0 && slot < 40 ? 'start' : i === shown.length - 1 && slot < 40 ? 'end' : 'middle', dx: i === shown.length - 1 && slot < 40 ? slot / 2 : i === 0 && slot < 40 ? -slot / 2 : 0}, hourName(x.t)));
    }));
}
function rounded(x, y, w, tall, r = 4) {
  r = Math.min(r, tall, w / 2);
  return `M${x} ${y + tall}V${y + r}q0 ${-r} ${r} ${-r}H${x + w - r}q${r} 0 ${r} ${r}V${y + tall}Z`;
}
function choose(t) { picked = t; draw(); }
function step(by) {
  const real = doc.hours.map((x) => x.t), at = real.indexOf(picked) + by;
  if (real[at] != null) { choose(real[at]); $(`hour-${picked}`)?.focus({preventScroll: true}); }
}

/* --------------------------------------------------------------------- the report */
const GOOD = [['gather trips', 'Trips to a field'], ['conversions', 'Times honey was made'], ['quests finished', 'Quests finished'], ['planters harvested', 'Planters harvested'], ['planters placed', 'Planters placed'], ['vicious bees', 'Vicious Bees'], ['mondo chick', 'Mondo Chicks']];
const BAD = [['reconnects', 'Disconnects'], ['resets', 'Resets'], ['missed fields', 'Missed fields'], ['missed stops', 'Missed stops'], ['cannon misses', 'Missed cannons'], ['lost walks home', 'Got lost on the way home'], ['trips without honey', 'Trips without honey'], ['off-field returns', 'Walked off the field'], ['unstuck', 'Got stuck'], ['blocked routes', 'Something in the way']];
const INNER = new Set(['wall bumps', 'edge turnarounds', 'missing routes', 'amulet popups closed']);
function sorted(counts) {
  const tokens = [], done = [], wrong = [], seen = new Set();
  for (const [key, name] of GOOD) if (seen.add(key) && counts[key]) done.push([name, counts[key]]);
  const bugs = sum(Object.entries(counts).filter(([k]) => k.startsWith('killed ') && seen.add(k)).map((x) => x[1]));
  if (bugs) done.push(['Bugs beaten', bugs]);
  for (const [key, name] of BAD) if (seen.add(key) && counts[key]) wrong.push([name, counts[key]]);
  for (const [key, n] of Object.entries(counts)) {
    if (seen.has(key) || INNER.has(key)) continue;
    if (key.startsWith('tokens: ')) tokens.push([first(key.slice(8)), n]);
    else if (key.endsWith(' (failed)')) wrong.push([`${stop(key.slice(0, -9))} didn't work`, n]);
    else done.push([stop(key), n]);
  }
  tokens.sort((a, b) => b[1] - a[1]);
  if (tokens.length > 8) tokens.push(['Other tokens', sum(tokens.splice(7).map((x) => x[1]))]);
  return {done, wrong, tokens};
}
const stop = (key) => nice(key.replace(/^(dispenser|booster|collect|boss|memory|quest visits|used|looked at) /, ''));
const list = (rows, face) => h('ul', {class: 'rows'}, rows.map(([name, n, key]) => h('li', {}, key && h('i', {class: `key ${key}`}), face && face(name), h('span', {}, name), h('span', {}, typeof n === 'number' ? n.toLocaleString() : n))));

function split(secs) {
  const all = KINDS.filter(([k]) => secs[k] >= 1), total = sum(all.map(([k]) => secs[k]));
  if (!total) return null;
  return h('div', {}, h('h3', {}, 'Where the time went'),
    h('div', {class: 'split', 'aria-hidden': 'true'}, all.map(([k]) => h('i', {class: k, style: {width: `${secs[k] / total * 100}%`}}))),
    list(all.map(([k, name]) => [name, `${span(secs[k])}, ${Math.round(secs[k] / total * 100)}%`, k])));
}
function minutes(x, width) {            // honey each minute, what it did then, and the backpack
  const L = 46, W = Math.max(240, width), cell = (W - L) / 60, HONEY = 150, STRIP = HONEY + 12, BAG = STRIP + 34, TALL = 74, H = BAG + TALL + 26;
  const most = ceiling(Math.max(...x.honey)), upto = x.none ? 60 : Math.max(x.did.trimEnd().length, 1);
  const X = (m) => L + m * cell, Y = (n) => HONEY - n / most * (HONEY - 14), B = (p) => BAG + TALL - p / 100 * TALL;
  const lines = [];
  let line = '';
  x.bag.forEach((p, m) => { if (p == null) { if (line) lines.push(line); line = ''; } else line += `${line ? 'L' : 'M'}${X(m) + cell / 2} ${B(p)}`; });
  if (line) lines.push(line);
  const cursor = h('line', {y1: 8, y2: BAG + TALL, stroke: 'var(--muted)', visibility: 'hidden'});
  const tip = h('div', {class: 'tip', hidden: true});
  const svg = h('svg', {class: 'plot', height: H, viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `Honey made each minute, ${short(sum(x.honey))} in all, with how full the backpack was`},
    (sum(x.honey) ? [0, .5, 1] : [0]).map((f) => [h('line', {x1: L, x2: W, y1: Y(most * f), y2: Y(most * f), stroke: f ? 'var(--line)' : 'var(--edge)'}), h('text', {x: L - 8, y: Y(most * f) + 5, 'text-anchor': 'end'}, f ? short(most * f) : '0')]),
    x.honey.map((n, m) => n > 0 && h('path', {d: rounded(X(m) + .5, Y(n), Math.max(1, cell - 1.5), HONEY - Y(n), 3), fill: 'var(--h)'})),
    [...x.did].map((k, m) => k !== ' ' && h('rect', {x: X(m), y: STRIP, width: cell + (x.did[m + 1] === k ? .5 : -1.5), height: 9, fill: `var(--${k})`})),
    [0, 100].map((p) => [h('line', {x1: L, x2: W, y1: B(p), y2: B(p), stroke: p ? 'var(--line)' : 'var(--edge)'}), h('text', {x: L - 8, y: B(p) + 5, 'text-anchor': 'end'}, `${p}%`)]),
    lines.map((d) => h('path', {d, fill: 'none', stroke: 'var(--ok)', 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round'})),
    h('text', {x: L, y: BAG - 7}, 'Backpack'),
    (W < 420 ? [0, 30, 60] : [0, 15, 30, 45, 60]).map((m) => h('text', {x: X(m), y: H - 4, 'text-anchor': m === 0 ? 'start' : m === 60 ? 'end' : 'middle'}, clock(x.t + m * 60))),
    cursor);
  const point = (e) => {
    const box = svg.getBoundingClientRect(), m = Math.floor(((e.clientX - box.left) * W / box.width - L) / cell);
    const off = m < 0 || m >= upto;
    tip.hidden = off;
    cursor.setAttribute('visibility', off ? 'hidden' : 'visible');
    if (off) return;
    cursor.setAttribute('x1', X(m) + cell / 2); cursor.setAttribute('x2', X(m) + cell / 2);
    const did = KINDS.find(([k]) => k === x.did[m]);
    tip.replaceChildren(h('b', {}, clock(x.t + m * 60)), did ? did[1] : 'Not running', h('br'), `${short(x.honey[m])} honey`, ...(x.bag[m] == null ? [] : [h('br'), `Backpack ${x.bag[m]}%`]));
    const at = X(m) / W * box.width;
    tip.style.left = `${Math.min(box.width - tip.offsetWidth, Math.max(0, at + (at > box.width / 2 ? -tip.offsetWidth - 12 : 16)))}px`;
    tip.style.top = '12px';
  };
  svg.addEventListener('pointermove', point);
  svg.addEventListener('pointerdown', point);
  svg.addEventListener('pointerleave', () => { tip.hidden = true; cursor.setAttribute('visibility', 'hidden'); });
  return h('div', {class: 'plotbox'}, svg, tip);
}
function minuteTable(x) {
  const rows = [];
  for (let m = 0; m < 60; m += 5) {
    const bags = x.bag.slice(m, m + 5).filter((p) => p != null), did = [...x.did.slice(m, m + 5)].filter((k) => k !== ' ');
    if (did.length) rows.push([clock(x.t + m * 60), short(sum(x.honey.slice(m, m + 5))), bags.length ? `${Math.max(...bags)}%` : '–']);
  }
  return h('table', {}, h('tr', {}, ['From', 'Honey', 'Fullest bag'].map((t) => h('th', {scope: 'col'}, t))), rows.map((r) => h('tr', {}, r.map((t) => h('td', {}, t)))));
}
const MOST = {'wealth clock': 5, 'pollen mark': 3, 'honey mark': 3, 'festive mark': 1, melody: 1, 'baby love': 1, 'bear morph': 1, 'jelly bean share': 1, 'guiding star': 1};
function buffs(x) {
  const looked = [...x.seen].filter((c) => c !== '.').length;
  const rows = Object.entries(x.buffs).map(([name, line]) => {
    const n = [...line].map((c) => (c === '.' ? null : parseInt(c, 16))), on = n.filter((v) => v > 0), most = MOST[name] || 10;
    return {name, n, most, up: on.length / looked, mean: sum(on) / on.length};
  }).filter((r) => r.up > 0).sort((a, b) => b.up - a.up);
  if (!rows.length) return null;
  return h('div', {}, h('h3', {}, 'Buffs, and how much of the hour they were on'),
    h('ul', {class: 'buffs'}, rows.map((r) => {
      const pct = Math.round(r.up * 100);
      // One strip for 60 minutes: the more stacks, the stronger the colour.
      const stops = r.n.map((v, m) => `${!v ? 'var(--cell)' : `color-mix(in oklab,var(--h) ${Math.round(35 + 65 * Math.min(1, v / r.most))}%,var(--cell))`} ${(m / .6).toFixed(2)}% ${((m + 1) / .6).toFixed(2)}%`);
      const count = r.most > 1 ? `, x${r.mean.toFixed(1).replace(/\.0$/, '')} on average` : '';
      return h('li', {title: `${first(r.name)}: on for ${pct}% of the hour${count}`}, h('span', {}, facePic(r.name), first(r.name)), h('i', {style: {background: `linear-gradient(90deg,${stops})`}}), h('span', {}, r.most > 1 ? `${pct}% x${Math.round(r.mean)}` : `${pct}%`));
    })));
}
let chartWidth = 0;
function report(all) {
  const at = all.findIndex((x) => x.t === picked), x = all[at], before = all[at - 1];
  const made = sum(x.honey), last = before && !before.none ? sum(before.honey) : 0, running = x.t + 3600 > now() && !x.none;
  const real = doc.hours.map((v) => v.t), page = wide(), edge = innerWidth <= 640 ? 36 : 72;      // the card's own (style.css)
  chartWidth = innerWidth > 900 ? (page - edge - 56) * 30 / 47 : page - edge;
  return part('report', [x, last, running, page, table, real.length, real[0]], () => {
    const {done, wrong, tokens} = sorted(x.counts), change = last && !running ? Math.round((made / last - 1) * 100) : 0;
    const fields = Object.entries(x.fields).filter((f) => f[1] >= 30).sort((a, b) => b[1] - a[1]).map(([n, s]) => [n, span(s)]);
    return {cls: 'card', kids: [
      h('div', {class: 'head'}, h('h2', {}, `${dayName(x.t)}, ${hourName(x.t)} to ${hourName(x.t + 3600)}`),
        h('div', {class: 'steps'},
          h('button', {id: 'before', 'aria-label': 'The hour before', disabled: picked === real[0], onclick: () => step(-1)}, '‹'),
          h('button', {id: 'after', 'aria-label': 'The hour after', disabled: picked === real[real.length - 1], onclick: () => step(1)}, '›'))),
      h('div', {class: 'report'},
        h('div', {},
          h('div', {class: 'sum'}, h('p', {class: 'muted'}, running ? 'Honey so far' : 'Honey earned'), h('b', {class: 'big'}, short(made)),
            running ? h('p', {class: 'muted'}, `${span(now() - x.t)} into the hour`) : last ? h('p', {}, h('b', {class: change < 0 ? 'down' : 'up'}, `${change < 0 ? '▼' : '▲'} ${Math.abs(change)}%`), h('span', {class: 'muted'}, ' against the hour before')) : null),
          split(x.secs),
          fields.length ? h('div', {}, h('h3', {}, 'Fields'), list(fields, fieldPic)) : null,
          done.length ? h('div', {}, h('h3', {}, 'Done'), list(done, itemPic)) : null,
          x.none ? null : h('div', {}, h('h3', {}, 'Went wrong'), wrong.length ? list(wrong) : h('p', {class: 'muted'}, 'Nothing'))),
        h('div', {},
          h('div', {}, h('div', {class: 'head', style: {'margin-bottom': '4px'}}, h('h3', {}, 'Honey each minute'), h('button', {id: 'astable', onclick: () => { table = !table; draw(); }}, table ? 'Show as chart' : 'Show as table')), table ? minuteTable(x) : minutes(x, chartWidth)),
          buffs(x),
          tokens.length ? h('div', {}, h('h3', {}, 'Tokens it went for'),
            h('ul', {class: 'tokens'}, tokens.map(([name, n]) => h('li', {}, facePic(name), h('b', {}, n.toLocaleString()), h('span', {}, name))))) : null)),
    ]};
  });
}
function hours(all) {
  return part('hours', [all.map((x) => [x.t, sum(x.honey)]), picked, wide()], () => ({cls: '', kids: [
    h('div', {class: 'head'}, h('h2', {}, 'Hourly reports'), h('p', {class: 'muted'}, 'Pick an hour to see its report')), h('div', {class: 'plotbox'}, hoursChart(all))]}));
}

/* --------------------------------------------------------------- planters and more */
function buffsNow() {
  const on = Object.entries(doc.buffs || {});
  if (!on.length || stateNow()[0] === 'away' || doc.state === 'stopped') return null;
  return part('buffs', on, () => ({cls: '', kids: [h('h3', {}, 'Buffs now'),
    h('ul', {class: 'chips'}, on.map(([name, n]) => h('li', {}, facePic(name), first(name), MOST[name] !== 1 && (name === 'bubble bloat' || name === 'balloon blessing' || n > 1) ? h('b', {}, `x${n}`) : null)))]}));
}
function rest() {
  const out = [];
  const soon = (doc.planters || []).map((p) => ({...p, left: Math.max(0, Math.round((p.ready - now()) / 60))}));
  const nectar = Object.entries(doc.nectar || {}).sort((a, b) => b[1] - a[1]);
  if (soon.length) out.push(part('planters', soon.map((p) => [p.planter, p.field, p.left]), () => ({cls: '', kids: [h('h2', {}, 'Planters out'),
    h('ul', {class: 'lanes'}, soon.map((p) => h('li', {style: {'--p': FIELDS.includes(p.field) ? `url(game/${file(p.field)}.jpg)` : 'none', '--c': NECTAR[p.nectar]}},
      PLANTERS.includes(file(p.planter)) ? pic(`planter_${file(p.planter)}`) : h('i', {class: 'pic'}),
      h('div', {}, h('b', {}, p.field), h('span', {}, `${p.planter} planter`)), h('b', {class: 'big'}, p.left ? span(p.left * 60) : 'Ready'),
      h('i', {class: 'meter'}, h('i', {style: {width: `${Math.min(100, Math.max(0, (now() - p.placed) / (p.ready - p.placed) * 100))}%`}})))))]})));
  if (nectar.length) out.push(part('nectar', nectar, () => ({cls: '', kids: [h('h2', {}, 'Nectar'),
    h('ul', {class: 'goals'}, nectar.map(([name, pct]) => h('li', {style: {'--c': NECTAR[name]}}, h('span', {}, NECTAR[name] && h('i', {class: 'sym', style: {'--n': `url(game/nectar_${name}.png)`}}), first(name)), h('b', {}, `${Math.round(pct)}%`), h('i', {class: 'meter'}, h('i', {style: {width: `${pct}%`}})))))]})));
  const box = parts.get('now') || parts.set('now', {el: h('div', {id: 'now'})}).get('now');
  box.el.className = out.length > 1 ? 'two' : '';
  fill(box.el, out);
  return out.length ? box.el : null;
}
function round() {                      // the fields it goes round, as places
  if ((doc.round || []).length < 2) return null;
  const live = stateNow()[0] === 'running' || stateNow()[0] === 'paused';
  const n = doc.round.length, W = wide(), small = W < 700;
  const one = n <= (small ? 3 : 6), per = one ? n : small ? (n === 4 ? 2 : 3) : 6;      // in a row, each second row half a cell in
  const w = Math.min(small ? 190 : 270, W / (one ? per : per + .5)), rows = Math.ceil(n / per);
  return part('round', [doc.round, doc.where, live, w], () => ({cls: '', kids: [h('h2', {}, 'Fields on the round'),
    h('ul', {class: 'wall', style: {height: `${Math.ceil(w * ((rows - 1) * .866 + 1.155) + 14)}px`, '--w': `${w}px`}}, doc.round.map((f, i) => {
      const here = live && doc.doing === 'Gathering in' && doc.where === f, row = Math.floor(i / per);
      return h('li', {style: {left: `${w * (i % per + row % 2 / 2)}px`, top: `${w * .866 * row}px`}}, cell(FIELDS.includes(f) ? file(f) : null, {class: here ? 'here' : ''}, h('span', {}, h('b', {}, f), here && h('small', {}, 'Here now'))));
    }))]}));
}
function logCard() {
  if (!(doc.log || []).length) return null;
  const box = parts.get('log') || parts.set('log', {el: h('details', {id: 'log'}, h('summary', {}, 'The last lines of the log'), h('pre'))}).get('log');
  const text = [...doc.log].reverse().join('\n'), pre = box.el.lastElementChild;
  if (pre.textContent !== text) pre.textContent = text;
  return box.el;
}

/* ------------------------------------------------------------------ the whole page */
function draw() {
  showState();
  if (!doc || waiting()) return;
  const all = lastHours(), real = doc.hours.map((x) => x.t);
  if (!real.includes(picked)) picked = real[real.length - 1] ?? null;
  fill($('page'), [
    band('top', [say(), gameNow(), bag()]),
    band('sky', [keys(), buffsNow()]),
    band('leaf', [round(), rest()]),
    band('reports', picked ? [hours(all), report(all)] : [part('none', 0, () => ({cls: 'card empty', kids: [h('h2', {}, 'No reports yet'), h('p', {}, 'They fill in by themselves once the macro runs.')]}))]),
    band('foot', [logCard()]),
  ].filter(Boolean));
}
function message(title, ...text) {
  doc = null;
  parts.clear();
  bands.clear();
  $('page').replaceChildren(band('top', [h('section', {class: 'say all'}, h('h2', {}, title), text.map((t) => (typeof t === 'string' ? h('p', {class: 'lead'}, t) : t))), h('section', {class: 'screen'}, comb('hive'))]));
}
async function ask(path = '') {
  const res = await fetch('/api/local' + path + (KEY ? `?key=${encodeURIComponent(KEY)}` : ''), {cache: 'no-store', signal: AbortSignal.timeout(15000)});
  const date = Date.parse(res.headers.get('date'));
  if (date && Math.abs(Date.now() - date) > 5000) skew = (Date.now() - date) / 1000; else skew = 0;
  return res;
}
async function look() {
  if (document.hidden) return;
  if (DEMO) { doc = demo(); return draw(); }
  try {
    const res = await ask();
    failed = false;
    if (res.status === 403) return message('This page needs the key', 'Open it from the macro’s window, or with the whole address that’s there for your phone.'), showState();
    if (!res.ok) throw new Error(res.status);
    doc = await res.json();
    if (doc.picture && doc.picture > shotAt) {
      const pic = await ask('/picture');
      if (pic.status === 200) { put(await pic.blob()); shotAt = doc.picture; }
    }
  } catch (e) { failed = true; }
  draw();
}
function put(blob) {
  if (shot) URL.revokeObjectURL(shot);
  shot = URL.createObjectURL(blob);
}
async function act(what) { await fetch(`/api/${what}${KEY ? `?key=${encodeURIComponent(KEY)}` : ''}`, {method: 'POST'}); look(); }

/* From any other device: a line to the website, on which the macro's numbers come in. */
let line = null, opened = 0, tries = 0;
function listen() {
  if (document.hidden || line) return;
  const ws = line = new WebSocket(`${location.origin.replace(/^http/, 'ws')}/api/live/${CODE}`);
  let heard = opened = Date.now();
  ws.binaryType = 'arraybuffer';
  const over = (code) => {
    if (line !== ws) return;
    line = null;
    clearInterval(beat);
    ws.close();
    if (code === 4404) return enter(`No macro uses the passcode ${pretty(CODE)}. Check it, and that “Watch from any device” is still on.`);
    if (code === 1000 && document.hidden) return;
    failed = true;
    if (doc) draw(); else message('No connection', code === 4429 ? 'Too many people are looking at this macro. It tries again by itself.' : 'It tries again by itself.');
    showState();
    setTimeout(listen, Math.min(60000, 2000 * 2 ** tries++));
  };
  const beat = setInterval(() => {
    if (document.hidden) over(1000);                      // nobody looks: the macro may rest
    else if (Date.now() - heard > 2.5 * PING) over(0);
    else if (ws.readyState === 1) ws.send('ping');
  }, PING);
  ws.onclose = (e) => over(e.code);
  ws.onmessage = async ({data}) => {
    heard = Date.now();
    if (data === 'pong') return;
    failed = false; tries = 0;
    if (typeof data === 'string') { skew = Date.now() / 1000 - JSON.parse(data).now; if (Math.abs(skew) < 5) skew = 0; return showState(); }
    if (new Uint8Array(data)[0] === 0xff) put(new Blob([data], {type: 'image/jpeg'}));
    else doc = await new Response(new Blob([data]).stream().pipeThrough(new DecompressionStream('gzip'))).json();
    if (line === ws) draw();
  };
  setTimeout(() => line === ws && draw(), PATIENCE + 100);
}
const pretty = (code) => `${code.slice(0, 4)}-${code.slice(4)}`;
function dashed(box, e) {                 // puts in the - by itself, and leaves the cursor where it was
  const typed = box.value.split('#').pop().replace(/[^0-9a-z]/gi, '').slice(0, 8);      // also of a whole link
  const before = box.value.slice(0, box.selectionStart).split('#').pop().replace(/[^0-9a-z]/gi, '').length;
  const from = (e.inputType || '').startsWith('delete') ? 5 : 4;    // or it could never be rubbed out
  const text = typed.length >= from ? pretty(typed) : typed;
  if (text === box.value) return;
  box.value = text;
  const at = Math.min(text.length, before + (before >= from ? 1 : 0));
  box.setSelectionRange(at, at);
}
function enter(wrong = '') {              // type in the passcode
  $('state').hidden = true;
  const said = h('p', {id: 'wrong', role: 'alert'}, wrong);
  const box = h('input', {id: 'code', name: 'code', placeholder: 'K7QM-4X2P', 'aria-describedby': 'wrong', autocomplete: 'off', autocapitalize: 'characters', autocorrect: 'off', spellcheck: 'false', enterkeyhint: 'go', oninput: (e) => dashed(box, e)});
  const go = (e) => {
    e.preventDefault();
    const code = plain(box.value);
    if (code.length !== 8) { said.textContent = 'A passcode has 8 letters and numbers.'; return box.focus(); }
    if (code === CODE) location.reload(); else location.hash = code;
  };
  message('Watch your macro', h('form', {id: 'enter', onsubmit: go}, h('label', {for: 'code'}, 'Passcode'), h('div', {}, box, h('button', {class: 'main'}, 'Watch')), said),
    'You find the passcode in Honeywise Macro on your PC, under Settings, Live tracker. Switch on “Watch from any device” there first. Or point your phone’s camera at the QR code beside it.');
  box.focus();
}

function phone() {
  const sheet = $('sheet');
  sheet.className = '';
  const open = () => {
    const qr = qrcode(0, 'M');
    qr.addData(location.href);
    qr.make();
    const n = qr.getModuleCount();
    let d = '';
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (qr.isDark(y, x)) d += `M${x} ${y}h1v1h-1z`;
    const copy = h('button', {onclick: async () => { try { await navigator.clipboard.writeText(location.href); copy.textContent = 'Copied'; } catch { copy.textContent = 'Copy it from the address bar'; } }}, 'Copy the link');
    sheet.replaceChildren(h('div', {class: 'head'}, h('h2', {}, 'Open on another device'), h('button', {onclick: () => sheet.close()}, 'Close')),
      h('p', {}, 'Point its camera at this code.'),
      h('div', {id: 'qr'}, h('svg', {viewBox: `0 0 ${n} ${n}`, 'shape-rendering': 'crispEdges', role: 'img', 'aria-label': 'QR code of this page’s link'}, h('path', {d, fill: '#000'}))),
      h('p', {}, `Or go to ${location.host}${location.pathname.replace(/\/$/, '')} and type in the passcode `, h('b', {}, pretty(CODE)), '.'),
      h('p', {style: {margin: '8px 0 14px'}}, 'Anyone with the passcode can look at your macro, so only give it to people you trust. They can’t change anything.'), copy);
    sheet.showModal();
  };
  if (typeof qrcode === 'function') open(); else document.head.append(h('script', {src: 'qrcode.js', onload: open}));
}

if (LOCAL) $('tools').append(h('button', {id: 'pause', class: 'main', onclick: () => act('pause')}, 'Pause'), h('button', {onclick: () => act('stop')}, 'Stop'));
else if (CODE) $('tools').append(h('button', {class: 'main', onclick: phone, title: 'Open on another device'}, 'Share'));
$('sheet').addEventListener('click', (e) => { if (e.target === $('sheet')) $('sheet').close(); });
addEventListener('hashchange', () => location.reload());
const watching = DEMO || LOCAL ? look : listen;
addEventListener('visibilitychange', watching);
if (DEMO || CODE || LOCAL) {
  watching();
  if (!CODE) setInterval(look, EVERY);
  setInterval(showState, 1000);
  new ResizeObserver(() => doc && draw()).observe($('page'));
} else enter();
