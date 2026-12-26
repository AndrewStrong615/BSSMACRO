/* Passes on what a macro sends to whoever has its link. It never looks inside.

   PUT /api/<room>            the numbers, packed by the macro (bssmacro/watch.py)
   PUT /api/<room>/picture    the game's picture, only sent while somebody looks
   GET of either              what was sent last

   A room is the start of the SHA-256 of the secret its macro sends with. So the link lets
   you look, only the macro can send, and there are no accounts to keep. */

import { DurableObject } from 'cloudflare:workers';

const MOST = { '': 300_000, '/picture': 600_000 };      // bytes
const LOOKING = 25_000;         // ms after a look that somebody still counts as watching
const KEEP = 25_000;            // ms between writes to the disk: the free plan counts them
const FORGET = 14 * 86_400_000; // ms after the last news that a room is emptied

const reply = (status, body = null, type = 'application/json') =>
  new Response(body, { status, headers: { 'Content-Type': type, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', Date: new Date().toUTCString() } });

async function roomOf(secret) {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(secret));
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, '0')).join('').slice(0, 32);
}

export default {
  async fetch(request, env) {
    const found = new URL(request.url).pathname.match(/^\/api\/([0-9a-f]{32})(\/picture)?$/);
    if (!found) return reply(404);
    const [, room, part = ''] = found;
    const stub = env.ROOMS.get(env.ROOMS.idFromName(room));
    if (request.method === 'GET') return stub.fetch(request);
    if (request.method !== 'PUT') return reply(405);
    const secret = (request.headers.get('Authorization') || '').replace(/^Bearer /, '');
    if (await roomOf(secret) !== room) return reply(403);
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
