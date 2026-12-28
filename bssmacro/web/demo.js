/* Made-up numbers for the example at #demo. */
'use strict';
function demo() {
  let seed = 11;
  const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  const t = Date.now() / 1000, start = Math.floor(t / 3600) * 3600, hours = [];
  const names = [['haste', 10, .95], ['balloon aura', 10, .9], ['focus', 10, .72], ['bomb combo', 10, .66], ['blue boost', 10, .58], ['melody', 1, .55], ['baby love', 1, .4], ['bear morph', 1, .33], ['pollen mark', 3, .2]];
  let phase = 4;
  for (let i = 21; i >= 0; i--) {
    if (i === 13 || i === 12) continue;
    const at = start - i * 3600, last = i ? 60 : Math.max(1, Math.floor((t - at) / 60)), good = .8 + rnd() * .5;
    const x = {t: at, honey: Array(60).fill(0), bag: Array(60).fill(null), did: '', seen: '', secs: {g: 0, h: 0, o: 0}, fields: {}, counts: {}, buffs: {}};
    let trips = 0;
    for (let m = 0; m < last; m++, phase++) {
      const p = phase % 19, k = p < 1 ? 'o' : p < 14 ? 'g' : p < 15 ? 'o' : 'h';
      if (!p) trips++;
      x.did += k; x.seen += '0';
      x.secs[k] += 60;
      x.bag[m] = k === 'g' ? Math.min(100, Math.round((p + rnd()) * 7.4)) : k === 'h' ? Math.max(0, Math.round(96 - (p - 14) * 24)) : p ? 97 : 0;
      x.honey[m] = Math.round((k === 'h' ? 5.2e9 + rnd() * 2.6e9 : k === 'g' ? 2e8 + rnd() * 5e8 : 0) * good);
    }
    x.did = x.did.padEnd(60); x.seen = x.seen.padEnd(60, '.');
    const parted = [['Pine Tree', .46], ['Bamboo', .24], ['Stump', .18], ['Pumpkin', .12]];
    x.fields = Object.fromEntries(parted.map(([f, k]) => [f, x.secs.g * k]));
    for (const [name, most, often] of names) {
      let level = 0, line = '';
      for (let m = 0; m < 60; m++) {
        level = rnd() < often ? Math.min(most, level + Math.ceil(rnd() * most * .5)) : 0;
        line += m >= last ? '.' : level === 10 ? 'A' : level;
      }
      x.buffs[name] = line;
    }
    const some = (n) => Math.round(n * last / 60 * (.8 + rnd() * .4));
    x.counts = {'gather trips': trips, conversions: trips, 'tokens: blue boost': some(64), 'tokens: token link': some(41), 'tokens: bomb': some(88), 'tokens: haste': some(37), 'tokens: focus': some(29), 'tokens: honey': some(52), 'dispenser wealth clock': 1, 'planters harvested': i % 4 ? 0 : 1, resets: i % 5 ? 0 : 1, reconnects: i === 14 ? 1 : 0};
    hours.push(x);
  }
  const run = hours.slice(-12), secs = {g: 0, h: 0, o: 0}, add = (a) => a.reduce((p, n) => p + n, 0);
  for (const x of run) for (const k in secs) secs[k] += x.secs[k];
  const p = (phase - 1) % 19, k = p < 1 ? 'o' : p < 14 ? 'g' : p < 15 ? 'o' : 'h', honey = add(run.map((x) => add(x.honey)));
  return {at: t, state: 'running', doing: k === 'g' ? 'Gathering in' : 'Now', where: k === 'g' ? 'Pine Tree' : k === 'h' ? 'Converting honey' : p ? 'Going home' : 'Leaving the hive',
    round: ['Pine Tree', 'Bamboo', 'Stump', 'Pumpkin'], honey: 431356957380 + honey, bag: hours[hours.length - 1].bag.findLast((x) => x != null), bag_limit: 95, hours,
    buffs: {haste: 7, 'balloon aura': 10, focus: 4, melody: 1, 'balloon blessing': 34, 'bubble bloat': 3.4}, nectar: {comforting: 82, motivating: 61, refreshing: 24},
    planters: [{planter: 'Blue Clay', field: 'Pine Tree', nectar: 'comforting', placed: t - 9000, ready: t + 5100}, {planter: 'Tacky', field: 'Dandelion', nectar: 'comforting', placed: t - 4000, ready: t + 9400}, {planter: 'Plastic', field: 'Coconut', nectar: 'refreshing', placed: t - 11000, ready: t + 1300}],
    session: {started: run[0].t + 60, honey, secs, counts: {}},
    log: ['Travelling: hive_to_pine_tree (cannon)', 'Gathering in pine tree (AI smart)', 'Going home: the backpack is full', 'Converting honey', 'Honey: 431,356,957,380']};
}
