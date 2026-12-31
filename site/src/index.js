/* Passes on what a macro sends to whoever types in its passcode. It never looks inside.

   /api/live/<passcode>       a line that stays open (a WebSocket). The macro's has its secret
                              with it, and sends the numbers and the game's picture. Anyone
                              else's only gets them (bssmacro/watch.py, bssmacro/web/app.js)

   The first macro to use a passcode owns it: another secret is turned away. There are no
   accounts to keep, and an open line on which nothing is said costs nothing.

   POST /api/relay/<room>     one of your accounts' card, answered with those of the others
                              (bssmacro/relay.py). Here who has the code may do both. Only on a
                              website of your own: ours has no room for it. */

import { DurableObject } from 'cloudflare:workers';

const MOST = 600_000;           // bytes of the numbers or of a picture
const MOST_LOOKING = 20;        // at one macro
const GONE_QUIET = 70_000;      // ms without a "ping" from a page, and nobody looks at it any more
const KEEP = 300_000;           // ms between writes to the disk: the free plan counts them
const FORGET = 14 * 86_400_000; // ms after the last news that a passcode is forgotten

const MOST_CARD = 20_000, MOST_PEOPLE = 12, WAIT = 20, GONE = 60_000;     // as in relay.py

const reply = (status, body = null, type = 'application/json') =>
  new Response(body, { status, headers: { 'Content-Type': type, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' } });

async function sha256(text) {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

const secretIn = (request) => (request.headers.get('Authorization') || '').replace(/^Bearer /, '');

async function relay(request, env, room) {
  if (!env.RELAYS) return reply(404);
  if (request.method !== 'POST') return reply(405);
  if ((await sha256(secretIn(request))).slice(0, 32) !== room) return reply(403);
  if (!(Number(request.headers.get('Content-Length')) <= MOST_CARD)) return reply(413);
  return env.RELAYS.get(env.RELAYS.idFromName(room)).fetch(request);
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname, meeting = path.match(/^\/api\/relay\/([0-9a-f]{32})$/);
    if (meeting) return relay(request, env, meeting[1]);
    const live = path.match(/^\/api\/live\/([0-9A-Z]{8})$/);
    if (!live) return reply(404);
    if (request.headers.get('Upgrade')?.toLowerCase() !== 'websocket') return reply(426);
    return env.ROOMS.get(env.ROOMS.idFromName(live[1])).fetch(request);
  },
};

/* One macro and the pages that look at it. It's put to sleep between two messages, lines
   and all, so whatever it has to know then is on the disk or on the lines themselves. */
export class Room extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.numbers = null;        // the newest; the picture is never kept, not even here
    this.kept = 0;
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair('ping', 'pong'));     // without waking up
  }

  lines(kind) { return this.ctx.getWebSockets(kind).filter((ws) => ws.readyState === WebSocket.OPEN); }

  pages(except) {               // those that look now. A phone that lost its signal never says goodbye
    return this.lines('page').filter((ws) => {
      if (ws === except) return false;
      const last = this.ctx.getWebSocketAutoResponseTimestamp(ws)?.getTime() ?? ws.deserializeAttachment();
      if (Date.now() - last < GONE_QUIET) return true;
      ws.close(1000);
      return false;
    });
  }

  tell(what) { for (const ws of this.lines('macro')) ws.send(what); }

  open(kind) {
    const [theirs, ours] = Object.values(new WebSocketPair());
    this.ctx.acceptWebSocket(ours, [kind]);
    ours.serializeAttachment(Date.now());
    return [ours, new Response(null, { status: 101, webSocket: theirs })];
  }

  async fetch(request) {
    const secret = secretIn(request), owner = await this.ctx.storage.get('owner');
    if (secret) {
      const me = await sha256(secret);
      if (owner && owner !== me) return reply(403);
      if (!owner) {
        await this.ctx.storage.put('owner', me);
        await this.ctx.storage.setAlarm(Date.now() + FORGET);
      }
      for (const old of this.lines('macro')) old.close(1000);     // it lost its line and is back
      const [ws, answer] = this.open('macro');
      ws.send(this.pages().length ? 'watch' : 'rest');
      return answer;
    }
    const [ws, answer] = this.open('page');
    // A browser can't see why a line was refused, only why it was closed.
    if (!owner) ws.close(4404);                 // a guess leaves nothing behind
    else if (this.pages().length > MOST_LOOKING) ws.close(4429);
    else {
      ws.send(JSON.stringify({ now: Date.now() / 1000 }));
      const last = this.numbers ?? await this.ctx.storage.get('numbers');
      if (last) ws.send(last);
      this.tell('watch');
    }
    return answer;
  }

  async webSocketMessage(ws, message) {
    if (!this.ctx.getTags(ws).includes('macro')) return;        // pages have no say
    if (message === 'forget') return this.forget();
    if (typeof message === 'string' || message.byteLength > MOST) return;
    const pages = this.pages();
    for (const page of pages) page.send(message);
    if (!pages.length) ws.send('rest');
    if (new Uint8Array(message, 0, 1)[0] === 0xff) return;      // a picture (JPEG)
    this.numbers = message;
    const now = Date.now();
    if (now - this.kept < KEEP) return;
    this.kept = now;
    await this.ctx.storage.put('numbers', message);
    if ((await this.ctx.storage.getAlarm() ?? 0) < now + FORGET / 2) await this.ctx.storage.setAlarm(now + FORGET);
  }

  async webSocketClose(ws) {
    if (this.ctx.getTags(ws).includes('page') && !this.pages(ws).length) this.tell('rest');
  }

  async forget() {
    this.numbers = null;
    this.kept = 0;
    await this.ctx.storage.deleteAlarm();
    await this.ctx.storage.deleteAll();
    for (const ws of this.lines()) ws.close(this.ctx.getTags(ws).includes('page') ? 4404 : 1000);
  }

  alarm() { return this.forget(); }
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
