# One_to_one

A free, simple **1-to-1 video calling** app for keeping family and friends
connected — built by Jason Gibbs (JB-Gibbs-Code).

It's peer-to-peer (your computer talks directly to theirs), with video, audio,
in-call chat, screen sharing, and optional remote control — no accounts, no
subscriptions, no middle-man server.

## What's in this repository

This repo hosts the small **click-to-call link page** (`index.html`) on GitHub
Pages. Email and webmail apps only make normal `https://` links clickable — they
won't linkify the app's own `one2one://` link. This page bridges that gap:

1. You email someone a link like
   `https://jb-gibbs-code.github.io/one2one/?host=…&port=5000&name=…`
2. They click it (it's a normal https link, so it's clickable).
3. This page forwards those details to `one2one://…`, which opens the
   One_to_one app on their computer and rings the person who sent the invite.

The page carries no data anywhere else — it just passes the call details from
the link straight to the app on the clicker's own machine.

## Using it

1. Put `index.html` in this repo (at the root).
2. Enable **GitHub Pages** (Settings → Pages → Deploy from branch → `main` / root).
3. In the One_to_one app, right-click your own contact → **Edit** → paste your
   Pages URL (e.g. `https://jb-gibbs-code.github.io/one2one/`) into the
   **Web link** field.

The One_to_one program itself (the `.pyw`) runs on Windows with Python. Click the
app's **Setup** button once to install what it needs, and the **Instructions**
button for the full how-to.

## A note on reachability

For internet calls, the person being called forwards TCP port **5000** on their
router once, and the caller uses their public IP (or a DDNS name). On the same
home Wi-Fi, no router setup is needed.

## Free to use

See `LICENSE.txt` — short version: it's free for everyone, made for families and
friends to stay in touch. Please use it responsibly and kindly.
