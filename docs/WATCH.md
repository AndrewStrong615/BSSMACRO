# Watching the macro from anywhere

The live view (Settings > Watch from your phone) shows what the macro does now, and a report of every hour of the last
two days. The same page (`bssmacro/web/`) opens in two ways:

| | Where | What it can do |
| --- | --- | --- |
| On the PC | http://localhost:8765, and over Wi-Fi with a key if you tick `lan` | Look, pause, stop |
| From anywhere | The link under Settings > Watch from your phone, once **Watch from anywhere** is on | Look only |

## How it works

* `bssmacro/history.py` writes down each hour while the macro runs. It only looks at
  pictures the macro takes anyway, in a thread of its own, and keeps two days in
  `data/history.json`.
* `bssmacro/watch.py` sends what the page shows to a small website, every 30 seconds, or
  every 5 while somebody looks. The game's picture is only sent while somebody looks, and
  can be switched off. Nothing ever connects to the PC, so no ports need opening.
* `site/` is that website: a Cloudflare Worker that keeps the last thing each macro sent.
  It's the macro's own page plus `src/index.js`, under a hundred lines.

## Who can see it

There are no accounts. Whoever has the link can look, so treat it like a password. It
can't be guessed (128 random bits), and it can't be used to send anything or to control
the macro. **Make a new link** leaves the old one without news.

Sent: the numbers on the page, the last 30 lines of the log with web addresses and file
paths taken out, and the picture of the game, which can show your Roblox name and the chat.
The website keeps the last numbers for two weeks after a macro goes quiet, and the picture
only in memory.

## The website online

It's at https://honeywise.andrew-strong.workers.dev (`SITE` in `bssmacro/watch.py`), in
andrew's free Cloudflare account, and each merge to `main` updates it by itself. To put up
your own:

1. Make a free account at https://dash.cloudflare.com/sign-up.
2. Go to **Workers & Pages** > **Create application** > **GitHub**, sign in to GitHub when
   it asks, and pick the repository.
3. Set the project name to `honeywise`, the branch to `main` and the root directory to
   `site`. Leave the build command empty and the deploy command as it is
   (`npx wrangler deploy`). Press **Save and Deploy**.
4. Open the address it ends with. It should say "Watch your macro from anywhere". If it
   shows the download page, the root directory is empty: Cloudflare then finds
   `docs/index.html` and puts that up. Set it under **Settings** > **Build** and retry the build.
5. Fill the address in as **Your own website for it** under Settings > Watch from your
   phone > More options.

**Room on the free plan:** 100,000 requests a day. A macro that runs around the clock sends
2,880 of them, so there's room for about 30 at once. Past that, sends fail until the next
day and the page says when it last heard from the macro; the macro itself plays on. The
paid plan ($5 a month) lifts it.

## Working on it

* The page with sample numbers: `python -m http.server -d bssmacro/web`, then open
  `http://localhost:8000/#demo`.
* The website on this PC: `npm install` and `npx wrangler dev` in `site/`, then put
  `http://localhost:8787` in as **Your own website for it**.
