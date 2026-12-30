/* Passes on what a macro sends to whoever has its link. It never looks inside.

   PUT /api/<room>            the numbers, packed by the macro (bssmacro/watch.py)
   PUT /api/<room>/picture    the game's picture, only sent while somebody looks
   GET of either              what was sent last

   A room is the start of the SHA-256 of the secret its macro sends with. So the link lets
   you look, only the macro can send, and there are no accounts to keep.

   POST /api/relay/<room>     one of your accounts' card, answered with those of the others
                              (bssmacro/relay.py). Here who has the code may do both. */

import { DurableObject } from 'cloudflare:workers';

const MOST = { '': 300_000, '/picture': 600_000 };      // bytes
const LOOKING = 25_000;         // ms after a look that somebody still counts as watching
const KEEP = 25_000;            // ms between writes to the disk: the free plan counts them
const FORGET = 14 * 86_400_000; // ms after the last news that a room is emptied

const MOST_CARD = 20_000, MOST_PEOPLE = 12, WAIT = 20, GONE = 60_000;     // as in relay.py

const reply = (status, body = null, type = 'application/json') =>
  new Response(body, { status, headers: { 'Content-Type': type, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', Date: new Date().toUTCString() } });

async function roomOf(secret) {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(secret));
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, '0')).join('').slice(0, 32);
}

const secretIn = (request) => (request.headers.get('Authorization') || '').replace(/^Bearer /, '');

async function relay(request, env, room) {
  if (request.method !== 'POST') return reply(405);
  if (await roomOf(secretIn(request)) !== room) return reply(403);
  if (!(Number(request.headers.get('Content-Length')) <= MOST_CARD)) return reply(413);
  return env.RELAYS.get(env.RELAYS.idFromName(room)).fetch(request);
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname, meeting = path.match(/^\/api\/relay\/([0-9a-f]{32})$/);
    if (meeting) return relay(request, env, meeting[1]);
    const found = path.match(/^\/api\/([0-9a-f]{32})(\/picture)?$/);
    if (!found) return reply(404);
    const [, room, part = ''] = found;
    const stub = env.ROOMS.get(env.ROOMS.idFromName(room));
    if (request.method === 'GET') return stub.fetch(request);
    if (request.method !== 'PUT') return reply(405);
    if (await roomOf(secretIn(request)) !== room) return reply(403);
    if (!(Number(request.headers.get('Content-Length')) <= MOST[part])) return reply(413);
    return stub.fetch(request);
  },
};

export class Room extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.looked = this.kept = 0;
    this.numbers = this.picture = null;     // the picture is only ever kept in memory
    ctx.blockConcurrencyWhile(async () => { this.numbers = (await ctx.storage.get('numbers')) ?? null; });
  }

  async fetch(request) {
    const picture = request.url.endsWith('/picture'), now = Date.now();
    if (request.method === 'GET') {
      if (!this.numbers) return reply(404);     // a guess at a link leaves nothing behind
      this.looked = now;
      if (picture) return this.picture ? reply(200, this.picture, 'image/jpeg') : reply(204);
      return reply(200, this.numbers, 'application/octet-stream');
    }
    const body = await request.arrayBuffer();
    if (body.byteLength > MOST[picture ? '/picture' : '']) return reply(413);
    if (picture) {
      this.picture = body;
      return reply(200, '{}');
    }
    this.numbers = body;
    if (now - this.kept > KEEP) {
      this.kept = now;
      await this.ctx.storage.put('numbers', body);
      if ((await this.ctx.storage.getAlarm() ?? 0) < now + FORGET / 2) await this.ctx.storage.setAlarm(now + FORGET);
    }
    return reply(200, JSON.stringify({ watched: now - this.looked < LOOKING }));
  }

  async alarm() {
    this.numbers = this.picture = null;
    await this.ctx.storage.deleteAll();
  }
}

/* The cards of accounts that work together, only in memory: they send them again anyway.
   The same as Room in bssmacro/relay.py. */
export class Relay extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.people = new Map();
    this.version = Date.now();          // not one that was seen before we were put to sleep
    this.waiting = new Set();
  }

  changed() {
    this.version += 1;
    for (const wake of this.waiting) wake();
    this.waiting.clear();
  }

  sweep() {
    for (const [who, p] of this.people) {
      if (Date.now() - p.at > GONE) {
        this.people.delete(who);
        this.changed();
      }
    }
  }

  async fetch(request) {
    let ask;
    try { ask = JSON.parse(await request.text()); } catch { return reply(400, '{}'); }
    if (typeof ask?.id !== 'string' || typeof ask.name !== 'string' || !Number.isFinite(ask.n) || !Number.isFinite(ask.now)
      || !ask.card || typeof ask.card !== 'object') return reply(400, '{}');
    const who = ask.id.slice(0, 64), name = ask.name.slice(0, 40), card = JSON.stringify(ask.card);
    this.sweep();
    if (ask.leave) {
      if (this.people.delete(who)) this.changed();
      return reply(200, JSON.stringify({ version: this.version, people: [] }));
    }
    for (const [k, p] of this.people) if (k !== who && p.name.toLowerCase() === name.toLowerCase()) return reply(409, '{}');
    const old = this.people.get(who);
    if (!old && this.people.size >= MOST_PEOPLE) return reply(429, '{}');
    if (!old || ask.n >= old.n) {
      this.people.set(who, { name, card, n: ask.n, now: ask.now, at: Date.now() });
      if (old?.name !== name || old.card !== card) this.changed();
    }
    const wait = Math.min(WAIT, Math.max(0, Number(ask.wait) || 0));
    if (this.version === ask.seen && wait) {
      await new Promise((wake) => {
        const timer = setTimeout(() => { this.waiting.delete(done); wake(); }, wait * 1000);
        const done = () => { clearTimeout(timer); wake(); };
        this.waiting.add(done);
      });
    }
    this.sweep();
    const people = [...this.people].filter(([k]) => k !== who)
      .map(([, p]) => ({ name: p.name, card: JSON.parse(p.card), now: p.now, age: (Date.now() - p.at) / 1000 }));
    return reply(200, JSON.stringify({ version: this.version, people }));
  }
}
