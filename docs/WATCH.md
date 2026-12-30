# The live tracker

It shows what the macro does now, and a report of every hour of the last two days. The same
page (`bssmacro/web/`) opens in two ways:

| | Where | What it can do |
| --- | --- | --- |
| On the PC | **Open** on the Home page, or http://localhost:8765. On your phone over Wi-Fi with **Let phones on your Wi-Fi watch** on, at the address under Settings > Live tracker | Look, pause, stop |
| From anywhere | The link under Settings > Live tracker, with a website of your own and **Watch from anywhere** on | Look only |

## How it works

* `bssmacro/history.py` writes down each hour while the macro runs. It only looks at
  pictures the macro takes anyway, in a thread of its own, and keeps two days in
  `data/history.json`.
* `bssmacro/watch.py` sends what the page shows to your website, every 30 seconds, or
  every 5 while somebody looks. The game's picture is only sent while somebody looks, and
  can be switched off. Nothing ever connects to the PC, so no ports need opening.
* `site/` is that website: a Cloudflare Worker that keeps the last thing the macro sent.
  It's the macro's own page plus `src/index.js`, under a hundred lines.

## Who can see it

There are no accounts. Whoever has the link can look, so treat it like a password. It
can't be guessed (128 random bits), and it can't be used to send anything or to control
the macro. **Make a new link** leaves the old one without news.

Sent: the numbers on the page, the last 30 lines of the log with web addresses and file
paths taken out, and the picture of the game, which can show your Roblox name and the chat.
The website keeps the last numbers for two weeks after a macro goes quiet, and the picture
only in memory.

## Putting up a website of your own

There's no shared one: everyone's macro would send to it, and Cloudflare's free plan has
room for about 30 that run around the clock. One of your own is free:

1. Fork this repository on GitHub, and make a free account at
   https://dash.cloudflare.com/sign-up.
2. Go to **Workers & Pages** > **Create application** > **GitHub**, sign in to GitHub when
   it asks, and pick the repository.
3. Set the project name to `honeywise-tracker`, the branch to `main` and the root directory
   to `site`. Leave the build command empty and the deploy command as it is
   (`npx wrangler deploy`). Press **Save and Deploy**.
4. Open the address it ends with. It should say "Watch your macro from anywhere". If it
   shows the download page, the root directory isn't `site`: set it under **Settings** >
   **Build** and retry the build.
5. Fill the address in as **Your own website for it** under Settings > Live tracker > From
   anywhere, and switch on **Watch from anywhere**.

## Working on it

* The page with sample numbers: `python -m http.server -d bssmacro/web`, then open
  `http://localhost:8000/#demo`.
* The website on this PC: `npm install` and `npx wrangler dev` in `site/`, then put
  `http://localhost:8787` in as **Your own website for it**.
