"""Posting dates, read the same way everywhere.

Rule (2026-11-04): a job's posting date is the date on the company's own website or ATS. When the
company shows no date, the job platform's date is used instead, and it is always labelled as the
platform's. When both exist, they are compared, so a wrong platform date is visible.
"""
import datetime as dt
import re

UNITS = {"m": 1 / 60, "min": 1 / 60, "mins": 1 / 60, "minute": 1 / 60, "minutes": 1 / 60,
         "h": 1, "hr": 1, "hrs": 1, "hour": 1, "hours": 1, "d": 24, "day": 24, "days": 24,
         "w": 168, "wk": 168, "wks": 168, "week": 168, "weeks": 168,
         "mo": 720, "mos": 720, "month": 720, "months": 720, "y": 8760, "yr": 8760, "year": 8760, "years": 8760}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _tz():
    """The time zone in memory/schedule.json (default America/New_York). Cowork's sandbox runs on UTC and must agree
    with the Mac on what "today" is."""
    import json
    from pathlib import Path
    f = Path(__file__).resolve().parent.parent / "memory" / "schedule.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("timezone") or "America/New_York"
    except (OSError, ValueError):
        return "America/New_York"


LOCAL_TZ = _tz()


def today_local():
    """Today's date in the configured time zone, the same on the Mac and in Cowork's UTC sandbox."""
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo(LOCAL_TZ)).date()


def now_local():
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo(LOCAL_TZ)).replace(tzinfo=None)


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def parse_age(text, now=None):
    """Hours since posting, from what a job site shows: "15 minutes ago", "1 hour", "1 day ago", "2h", "3d",
    "Posted 30+ Days Ago", "an hour ago", "yesterday", "just now", "Oct 22, 2026", "2026-10-22". None if unreadable."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    now = now or now_utc()
    t = str(text).strip().lower().replace("about ", "").replace("over ", "")
    if not t:
        return None
    if re.search(r"just now|moments? ago|few seconds|just posted|^new$", t):
        return 0.0
    if re.search(r"\byesterday\b", t):
        return 24.0
    if re.search(r"\btoday\b", t):
        return None   # a day, not a time: too vague to rank by
    m = re.search(r"(\d+(?:\.\d+)?|an?|one)\s*\+?\s*(minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|wks?|w|months?|mos?|years?|yrs?|y)\b", t)
    if m:
        n = 1.0 if not m.group(1)[0].isdigit() else float(m.group(1))
        return n * UNITS[m.group(2)]
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        d = dt.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=dt.timezone.utc)
        return max((now - d).total_seconds() / 3600, 0)
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2}),?\s*(\d{4})?", t)
    if m:
        d = dt.datetime(int(m.group(3) or now.year), MONTHS[m.group(1)], int(m.group(2)), tzinfo=dt.timezone.utc)
        return max((now - d).total_seconds() / 3600, 0)
    return None


def posted_at(hours, seen_at=None):
    """The moment a relative age points to, so it keeps aging correctly after the page was read."""
    if hours is None:
        return ""
    seen = seen_at or now_utc()
    return (seen - dt.timedelta(hours=float(hours))).strftime("%Y-%m-%dT%H:%MZ")


def hours_since(stamp, now=None):
    """Hours from an ISO date or time until now. Date only counts whole days."""
    if not stamp:
        return None
    now = now or now_utc()
    try:
        if "T" in stamp:
            t = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if not t.tzinfo:
                t = t.replace(tzinfo=dt.timezone.utc)
            return max((now - t).total_seconds() / 3600, 0)
        return (now.date() - dt.date.fromisoformat(stamp[:10])).days * 24
    except ValueError:
        return None


def age_words(h):
    if h is None:
        return "no date shown"
    if h < 1:
        return f"{max(round(h * 60), 1)} minutes ago"
    if h < 48:
        return f"{h:.0f} hours ago" if round(h) != 1 else "1 hour ago"
    return f"{h / 24:.0f} days ago"


def compare(official_hours, platform_hours, platform):
    """One line comparing the two dates, or '' when they agree within a day or one is missing."""
    if official_hours is None or platform_hours is None:
        return ""
    gap = official_hours - platform_hours
    if abs(gap) <= 24:
        return f"{platform} and the company site agree (within a day)"
    if gap > 0:
        return f"{platform} shows it as {age_words(platform_hours)}, but the company posted it {age_words(official_hours)}: {platform} is off by {gap / 24:.0f} days (likely a repost)"
    return f"{platform} shows {age_words(platform_hours)}, the company site {age_words(official_hours)}"


def freshness_bucket(h):
    """Ranking step for an age: 15, 30, 45 minutes, 1 hour, then each hour up to 1 day, then each day."""
    if h is None:
        return 10_000
    if h <= 1:
        return max(1, -(-round(h * 60) // 15))                  # 1..4 = 15, 30, 45, 60 minutes
    if h <= 24:
        return 4 + -(-int(h * 60) // 60) - 1                     # 5..27 = 2 hours .. 24 hours
    return 27 + -(-int(h) // 24) - 1                             # 28.. = 2 days, 3 days ...


def freshness_label(h):
    """The label for that step: 'within 15 minutes', 'within 2 hours', '3 days ago'."""
    b = freshness_bucket(h)
    if b == 10_000:
        return "no date"
    if b <= 4:
        return f"within {b * 15} minutes" if b < 4 else "within 1 hour"
    if b <= 27:
        return f"within {b - 3} hours"
    days = b - 27
    return "1 day ago" if days == 1 else f"{days} days ago"
