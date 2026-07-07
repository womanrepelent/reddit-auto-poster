# Recurring Reddit Poster

A small Python tool that posts to Reddit on a recurring schedule you define in
a config file. Uses Reddit's official API (via [PRAW](https://praw.readthedocs.io/))
and OAuth login — no scraping or browser automation involved.

## What it does

- Reads a list of "jobs" from `config.yaml` (subreddit, title, body or link, schedule).
- Uses cron-style schedules (`"0 9 * * 1"` = every Monday at 9am, etc.).
- Runs continuously and fires each post at its scheduled time.
- Logs every action (and every failure) to `logs/reddit_poster.log` and the console.
- Supports a `dry_run` mode so you can test schedules without actually posting.
- Includes a minimum-gap throttle between posts as a safety net against
  accidental spam.

## Setup

You have two options for installing dependencies:

### Option A: One-step setup script (recommended)

This creates a virtual environment and installs everything for you.

- **Mac/Linux**: `bash setup.sh`
- **Windows**: `setup.bat` (double-click it, or run it from a terminal)

Then activate the environment whenever you come back to work on this:
- Mac/Linux: `source venv/bin/activate`
- Windows: `venv\Scripts\activate`

### Option B: Auto-install on first run

If you'd rather not bother with a virtual environment, just run the script
directly — it checks for missing packages (`praw`, `apscheduler`, `pyyaml`,
`python-dotenv`) and installs them automatically the first time you run it:

```bash
python reddit_poster.py --list
```

You'll see an "Installing missing dependencies..." message the first time;
after that it runs normally. (You can still install everything manually with
`pip install -r requirements.txt` if you prefer.)

---

1. **Install dependencies** — see Option A or B above.

2. **Create a Reddit API app**
   Go to https://www.reddit.com/prefs/apps → "create app" → choose type **script**.
   You'll get a `client_id` (under the app name) and a `client_secret`.

3. **Set credentials**
   ```bash
   cp .env.example .env
   ```
   Then edit `.env` with your client id/secret and your Reddit username/password.
   (Reddit script-type apps authenticate with your account's username/password
   plus the app's client id/secret — that's expected and normal for this app type.)

4. **Configure your recurring posts**
   Edit `config.yaml`. Each entry under `posts:` is one recurring post. See the
   comments in that file for the cron schedule format and available fields.

## Running it

Check what's configured and when it'll next fire, without posting anything:
```bash
python reddit_poster.py --list
```

Test a specific job right now without it actually going live:
```bash
python reddit_poster.py --run-once weekly_discussion --dry-run
```

Actually fire one job immediately (useful for testing you're wired up correctly):
```bash
python reddit_poster.py --run-once weekly_discussion
```

Start the real scheduler (this is the "set it and forget it" mode — it needs to
keep running for posts to fire on time):
```bash
python reddit_poster.py
```

## Keeping it running long-term

The scheduler only fires posts while the process is alive, so for real recurring
use you'll want to run it somewhere persistent:

- **systemd** (Linux): create a unit file that runs `python reddit_poster.py`
  with `Restart=on-failure`.
- **tmux / screen**: simplest option for a personal VPS — start a session, run
  the script, detach.
- **Docker**: wrap it in a container with a restart policy.

## Important notes on Reddit's rules

- Many subreddits restrict or ban automated/bot posting, or require mod
  approval first — check each subreddit's rules before scheduling posts there.
- Reddit's API terms require reasonable rate limiting (this script includes a
  configurable minimum gap between posts) and prohibit spam/manipulation.
- If your account or app doesn't already have some organic history/karma,
  new accounts posting on a rigid schedule can get flagged — consider adding
  natural randomness to timing and reviewing Reddit's self-promotion
  guidelines (generally, no more than ~1 in 10 posts should be your own
  promotional content on subs where that applies).

## Extending it

Some straightforward additions if you need them later:
- Image/gallery posts (PRAW supports `subreddit.submit_image` /
  `submit_gallery`).
- Rotating a list of bodies/titles instead of one fixed template.
- Posting to multiple subreddits from one job.
- Sending yourself a Slack/email notification on post failure.
