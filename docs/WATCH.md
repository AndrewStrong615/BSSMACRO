# The live tracker

It shows what the macro does now, and a report of every hour of the last two days. The same
page (`bssmacro/web/`) opens in two ways:

| | Where | What it can do |
| --- | --- | --- |
| On the PC | **Open** on the Home page, or http://localhost:8765. On your phone over Wi-Fi with **Let phones on your Wi-Fi watch** on, at the address under Settings > Live tracker | Look, pause, stop |
| On any device | **Turn it on** under Settings > Live tracker > On any device. Then scan the QR code, or open https://honeywise.andrew-strong.workers.dev/watch and type in the passcode | Look only |

## How it works

* `bssmacro/history.py` writes down each hour while the macro runs. It only looks at
  pictures the macro takes anyway, in a thread of its own, and keeps two days in
  `data/history.json`.
* `bssmacro/watch.py` keeps a line open to the website and sends what the page shows: once
  every 15 minutes, or every 5 seconds while somebody looks. The game's picture is only
  sent while somebody looks, and can be switched off. Nothing ever connects to the PC, so
  no ports need opening.
* `site/src/index.js` is that website: a Cloudflare Worker that hands on what the macro sends.
  The wrangler.jsonc at the top puts it beside the download page, with the macro's own page
  at `/watch`. Each merge to `main` puts both online.

## Who can see it

There are no accounts. Whoever has the passcode (or the link, which holds it) can look, so
treat it like a password. It can't be used to send anything or to control the macro: for that
the website wants a secret that only the PC has. **New passcode** throws out everyone who looks
with the old one.

A passcode is 8 letters and digits, about 650 billion of them. Trying them all out isn't a
way in: at the 100,000 calls a day the free plan takes, finding any of 1,000 macros would
take some 18 years.

Sent: the numbers on the page, the last 30 lines of the log with web addresses and file
paths taken out, and the picture of the game, which can show your Roblox name and the chat.
The website keeps the last numbers, for two weeks after a macro goes quiet or until you switch
it off, and never the picture. Whoever runs the website could look at what goes through it.

## What the website can take

It runs on Cloudflare's free plan. By our sums (limits as of December 2026):

* A macro nobody looks at sends about 100 messages a day and writes each to the disk. With
  100,000 writes a day that's room for some 1,000 macros around the clock.
* An hour of looking is about 1,500 messages, which count as 75 of the 100,000 calls a day.

When it's full, the tracker says it's too busy until midnight UTC. The download page stays up,
as plain pages don't count, and the macro plays on either way.

## Putting up a website of your own

You don't need one, but then nothing goes through ours. It's free:

1. Fork this repository on GitHub, and make a free account at
   https://dash.cloudflare.com/sign-up.
2. Go to **Workers & Pages** > **Create application** > **GitHub**, sign in to GitHub when
   it asks, and pick the repository.
3. Set the project name to `honeywise-tracker`, the branch to `main` and the root directory
   to `site`. Leave the build command empty and the deploy command as it is
   (`npx wrangler deploy`). Press **Save and Deploy**.
4. Open the address it ends with. It should ask for a passcode. If it shows the download
   page, the root directory isn't `site`: set it under **Settings** > **Build** and retry the
   build.
5. Fill the address in as **Your own tracker website** under Settings > Live tracker > More
   options, and switch on **Watch from any device**.

## Helper accounts

A website of your own can also be where your accounts meet, if they aren't on one network
(Extra jobs > Helper accounts > **Website**). Ours can't: that would take too much of it. If you
put yours up before that was added, update your fork on GitHub (**Sync fork**), and Cloudflare
puts the new version online by itself.

* `bssmacro/relay.py` is the macro's side: each account sends a card with what it does when
  that changes, and waits for the cards of the others. When one hosts, it does what the
  website does otherwise.
* The website keeps the cards only in memory. A card says the account's name, its field, its
  jobs and its server's id, never the link of a private server.
* Whoever has the code can join, so treat it like a password. It's sent to the host or the
  website you typed in and nowhere else. Between PCs of one network it's sent unencrypted, so
  don't host on a network you share with strangers.
* Accounts connected around the clock keep the website busy all day: by our sums about
  10,800 of the 13,000 GB-seconds a day that Cloudflare's free plan had in December 2026.
  So it can run out when more than one group uses it, and then it stops until midnight UTC.
  On one network, let one of the accounts host instead.

## Working on it

* The page with sample numbers: `python -m http.server -d bssmacro/web`, then open
  `http://localhost:8000/#demo`.
* Our website on this PC: `npm install` in `site/`, then `site/node_modules/.bin/wrangler dev`
  at the top. Put `http://localhost:8787/watch` in as **Your own tracker website**. For one of
  your own, run it in `site/` and leave `/watch` out.
* The tracker's test against it:
  `WATCH_SITE=http://localhost:8787/watch python -m pytest -q tests/test_watch.py`.
* The helper accounts' tests, with the one in `site/`:
  `RELAY_SITE=http://localhost:8787 python -m pytest -q tests/test_team.py`.
