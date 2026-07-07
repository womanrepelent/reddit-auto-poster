#!/usr/bin/env python3
"""
Recurring Reddit Poster
------------------------
Automates posting to Reddit on a recurring schedule, defined in config.yaml.

Usage:
    python reddit_poster.py                     # run the scheduler (stays running)
    python reddit_poster.py --run-once JOB_ID    # immediately fire one job, then exit
    python reddit_poster.py --list               # list configured jobs and next run times
    python reddit_poster.py --config other.yaml  # use a different config file

Setup:
    1. pip install -r requirements.txt
    2. cp .env.example .env   and fill in your Reddit API credentials
    3. Edit config.yaml to define your recurring posts
    4. Run it. Keep it running (e.g. via systemd, tmux, or a small server) so the
       scheduler can fire posts at the right times.
"""

import argparse
import datetime
import importlib
import json
import logging
import os
import random
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler

# ---------------------------------------------------------------------------
# Auto-install missing dependencies before importing them.
# Maps: pip package name -> the name you import it as.
# ---------------------------------------------------------------------------
REQUIRED_PACKAGES = {
    "praw": "praw",
    "APScheduler": "apscheduler",
    "PyYAML": "yaml",
    "python-dotenv": "dotenv",
}


def ensure_dependencies():
    missing = []
    for pip_name, import_name in REQUIRED_PACKAGES.items():
        try:
            importlib.import_module(import_name)
        except ImportError:
            missing.append(pip_name)

    if not missing:
        return

    print(f"Installing missing dependencies: {', '.join(missing)} ...")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", *missing])
    except subprocess.CalledProcessError:
        # Some environments (Debian/Ubuntu system Python, some Linux distros)
        # block pip installs unless this flag is passed.
        print("Retrying install with --break-system-packages ...")
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--break-system-packages", *missing]
        )

    # Re-check everything actually imports now.
    still_missing = []
    for pip_name, import_name in REQUIRED_PACKAGES.items():
        try:
            importlib.import_module(import_name)
        except ImportError:
            still_missing.append(pip_name)

    if still_missing:
        print(
            "Could not automatically install: "
            + ", ".join(still_missing)
            + "\nPlease run manually: pip install "
            + " ".join(still_missing)
        )
        sys.exit(1)


ensure_dependencies()

import praw
import yaml
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from dotenv import load_dotenv

LOG_DIR = "logs"
LOG_FILE = os.path.join(LOG_DIR, "reddit_poster.log")
STATE_FILE = "poster_state.json"
    

def _load_state():
    """
    Tracks, per job id, the last calendar date (YYYY-MM-DD) that job was
    scheduled/posted for. This survives restarts, so if the script crashes
    and gets restarted the same day, it will NOT roll a second random time
    and post twice.
    """
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        log.warning(f"Could not read {STATE_FILE} ({e}), starting with empty state.")
        return {}


def _save_state(state):
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(state, f, indent=2)
    except OSError as e:
        log.error(f"Could not write {STATE_FILE}: {e}")


def _already_handled_today(job_id, today_str):
    state = _load_state()
    return state.get(job_id) == today_str


def _mark_handled_today(job_id, today_str):
    state = _load_state()
    state[job_id] = today_str
    _save_state(state)


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    logger = logging.getLogger("reddit_poster")
    logger.setLevel(logging.INFO)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    file_handler = RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=5)
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(fmt)
    logger.addHandler(console_handler)

    return logger


log = setup_logging()


def load_config(path):
    if not os.path.exists(path):
        log.error(f"Config file not found: {path}")
        sys.exit(1)
    with open(path, "r") as f:
        return yaml.safe_load(f)


def get_reddit_client():
    """Build an authenticated PRAW client from environment variables."""
    load_dotenv()
    required = [
        "REDDIT_CLIENT_ID",
        "REDDIT_CLIENT_SECRET",
        "REDDIT_USERNAME",
        "REDDIT_PASSWORD",
        "REDDIT_USER_AGENT",
    ]
    missing = [v for v in required if not os.getenv(v)]
    if missing:
        log.error(
            "Missing required environment variables: "
            + ", ".join(missing)
            + ". Copy .env.example to .env and fill it in."
        )
        sys.exit(1)

    reddit = praw.Reddit(
        client_id=os.getenv("REDDIT_CLIENT_ID"),
        client_secret=os.getenv("REDDIT_CLIENT_SECRET"),
        username=os.getenv("REDDIT_USERNAME"),
        password=os.getenv("REDDIT_PASSWORD"),
        user_agent=os.getenv("REDDIT_USER_AGENT"),
    )
    # Confirm auth works and we're not read-only.
    try:
        reddit.user.me()
    except Exception as e:
        log.error(f"Reddit authentication failed: {e}")
        sys.exit(1)

    return reddit


def render_placeholders(text):
    now = datetime.datetime.now()
    return (
        text.replace("{date}", now.strftime("%Y-%m-%d"))
        .replace("{week}", now.strftime("Week %W, %Y"))
    )


_last_post_time = 0  # module-level throttle tracker


def submit_post(reddit, job, settings, dry_run_override=None):
    """Submit a single post to Reddit based on a job definition."""
    global _last_post_time

    job_id = job.get("id", "unnamed_job")
    subreddit_name = job["subreddit"]
    title = render_placeholders(job["title"])
    post_type = job.get("post_type", "text")
    dry_run = settings.get("dry_run", False) if dry_run_override is None else dry_run_override

    min_gap = settings.get("min_seconds_between_posts", 0)
    elapsed = time.time() - _last_post_time
    if elapsed < min_gap:
        wait = min_gap - elapsed
        log.info(f"[{job_id}] Throttling: waiting {wait:.0f}s before posting.")
        time.sleep(wait)

    if dry_run:
        log.info(
            f"[DRY RUN] Would post to r/{subreddit_name} | title='{title}' | type={post_type}"
        )
        return

    try:
        subreddit = reddit.subreddit(subreddit_name)

        if post_type == "text":
            body = render_placeholders(job.get("body", ""))
            submission = subreddit.submit(
                title=title,
                selftext=body,
                nsfw=job.get("nsfw", False),
                spoiler=job.get("spoiler", False),
            )
        elif post_type == "link":
            submission = subreddit.submit(
                title=title,
                url=job["url"],
                nsfw=job.get("nsfw", False),
                spoiler=job.get("spoiler", False),
            )
        else:
            log.error(f"[{job_id}] Unknown post_type '{post_type}', skipping.")
            return

        flair_text = job.get("flair_text")
        if flair_text:
            try:
                submission.flair.select(flair_template_id=None, text=flair_text)
            except Exception as flair_err:
                log.warning(f"[{job_id}] Could not set flair: {flair_err}")

        _last_post_time = time.time()
        log.info(f"[{job_id}] Posted successfully: {submission.shortlink}")

    except praw.exceptions.RedditAPIException as e:
        for sub_error in e.items:
            log.error(f"[{job_id}] Reddit API error: {sub_error}")
    except Exception as e:
        log.error(f"[{job_id}] Failed to post: {e}")


def _parse_hhmm(value):
    """Parse 'HH:MM' into (hour, minute) ints."""
    hour_str, minute_str = value.strip().split(":")
    return int(hour_str), int(minute_str)


def _cron_dow_today(now):
    """Convert Python's Monday=0..Sunday=6 to cron's Sunday=0..Saturday=6."""
    return (now.weekday() + 1) % 7


def schedule_random_daily_post(scheduler, reddit, job, settings, reference_time=None):
    """
    Pick one random time within [window_start, window_end] for 'today' (relative
    to reference_time, or now) and schedule a single one-off post at that time,
    provided today is an allowed day and the window hasn't already passed.

    Guards against double-posting: once a day has been scheduled (or posted),
    it's recorded in poster_state.json. Even if the script crashes and restarts
    later the same day, it will NOT roll a second random time.
    """
    tz = scheduler.timezone
    now = reference_time or datetime.datetime.now(tz)
    today_str = now.strftime("%Y-%m-%d")
    job_id = job["id"]

    if _already_handled_today(job_id, today_str):
        log.info(f"[{job_id}] Already scheduled/posted for {today_str}, skipping (no duplicate).")
        return

    allowed_days = job.get("days_of_week", [1, 2, 3, 4, 5, 6])  # default Mon-Sat, no Sunday
    if _cron_dow_today(now) not in allowed_days:
        log.info(f"[{job_id}] Today is not an allowed posting day, skipping.")
        return

    start_h, start_m = _parse_hhmm(job.get("window_start", "05:00"))
    end_h, end_m = _parse_hhmm(job.get("window_end", "18:00"))

    window_start = now.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
    window_end = now.replace(hour=end_h, minute=end_m, second=0, microsecond=0)

    if now > window_end:
        log.info(f"[{job_id}] Today's posting window has already passed, skipping until tomorrow.")
        return

    earliest = max(now, window_start)
    if earliest >= window_end:
        log.info(f"[{job_id}] No time left in today's window, skipping until tomorrow.")
        return

    seconds_of_slack = int((window_end - earliest).total_seconds())
    run_time = earliest + datetime.timedelta(seconds=random.randint(0, seconds_of_slack))

    job_instance_id = f"{job_id}_{run_time.strftime('%Y%m%d')}"
    scheduler.add_job(
        submit_post,
        trigger=DateTrigger(run_date=run_time, timezone=tz),
        args=[reddit, job, settings],
        id=job_instance_id,
        name=job_instance_id,
        misfire_grace_time=3600,
        replace_existing=True,
    )

    # Record immediately so a restart before the post fires can't roll a
    # second time for today. This means "handled today" = scheduled today,
    # which is the guarantee that matters: at most one post attempt per day.
    _mark_handled_today(job_id, today_str)

    log.info(f"[{job_id}] Today's random post scheduled for {run_time.strftime('%Y-%m-%d %H:%M:%S %Z')}")


def build_scheduler(reddit, config):
    scheduler = BlockingScheduler(timezone=config.get("settings", {}).get("timezone", "UTC"))
    settings = config.get("settings", {})

    for job in config.get("posts", []):
        if not job.get("enabled", True):
            log.info(f"Skipping disabled job: {job.get('id')}")
            continue

        if job.get("schedule_type") == "random_daily":
            # Roll today's random time right now (covers the case where the
            # script is started mid-day and today's window hasn't passed yet).
            schedule_random_daily_post(scheduler, reddit, job, settings)

            # Every midnight, roll a fresh random time for the new day.
            scheduler.add_job(
                schedule_random_daily_post,
                trigger=CronTrigger(hour=0, minute=5, timezone=scheduler.timezone),
                args=[scheduler, reddit, job, settings],
                id=f"{job['id']}_daily_roller",
                name=f"{job['id']}_daily_roller",
                misfire_grace_time=3600,
            )
            window = f"{job.get('window_start', '05:00')}-{job.get('window_end', '18:00')}"
            log.info(f"Scheduled random-time job '{job['id']}' -> r/{job['subreddit']} daily within {window}")

        else:
            trigger = CronTrigger.from_crontab(job["schedule"])
            scheduler.add_job(
                submit_post,
                trigger=trigger,
                args=[reddit, job, settings],
                id=job["id"],
                name=job["id"],
                misfire_grace_time=3600,
            )
            log.info(f"Scheduled job '{job['id']}' -> r/{job['subreddit']} on '{job['schedule']}'")

    return scheduler


def list_jobs(config):
    settings = config.get("settings", {})
    tz_name = settings.get("timezone", "UTC")
    scheduler = BlockingScheduler(timezone=tz_name)

    for job in config.get("posts", []):
        status = "enabled" if job.get("enabled", True) else "disabled"

        if job.get("schedule_type") == "random_daily":
            window = f"{job.get('window_start', '05:00')}-{job.get('window_end', '18:00')}"
            days = job.get("days_of_week", [1, 2, 3, 4, 5, 6])
            day_names = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
            days_str = ",".join(day_names[d] for d in sorted(days))
            print(f"- {job['id']} [{status}] -> r/{job['subreddit']} | random time in {window} ({tz_name}) on: {days_str}")
        else:
            print(f"- {job['id']} [{status}] -> r/{job['subreddit']} | schedule: {job['schedule']}")
            if job.get("enabled", True):
                trigger = CronTrigger.from_crontab(job["schedule"])
                next_fire = trigger.get_next_fire_time(None, datetime.datetime.now(trigger.timezone))
                print(f"    next run: {next_fire}")


def main():
    parser = argparse.ArgumentParser(description="Automate recurring Reddit posts.")
    parser.add_argument("--config", default="config.yaml", help="Path to config YAML file")
    parser.add_argument("--run-once", metavar="JOB_ID", help="Run a single job immediately and exit")
    parser.add_argument("--list", action="store_true", help="List configured jobs and next run times")
    parser.add_argument("--dry-run", action="store_true", help="Force dry-run mode (no real posting)")
    args = parser.parse_args()

    config = load_config(args.config)

    if args.list:
        list_jobs(config)
        return

    reddit = get_reddit_client()
    settings = config.get("settings", {})

    if args.run_once:
        job = next((j for j in config.get("posts", []) if j["id"] == args.run_once), None)
        if not job:
            log.error(f"No job found with id '{args.run_once}'")
            sys.exit(1)
        submit_post(reddit, job, settings, dry_run_override=args.dry_run)
        return

    scheduler = build_scheduler(reddit, config)
    log.info("Scheduler starting. Press Ctrl+C to stop.")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("Scheduler stopped.")


if __name__ == "__main__":
    main()
