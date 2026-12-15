#!/usr/bin/env python3
"""Find new hackathons and send their titles and official links to Telegram."""
import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
SEEN_FILE = HERE / "seen.json"
IST = timezone(timedelta(hours=5, minutes=30))
MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]
MONTH = (r"(?P<{0}>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|"
         r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b")
DEADLINE = re.compile(
    r"(?:registrations?|applications?|apply|register|deadline|last date)[^.\n]{0,60}?"
    r"\b(?:(?P<d1>\d{1,2})(?:st|nd|rd|th)?\s+" + MONTH.format("m1") +
    r"|" + MONTH.format("m2") + r"\s+(?P<d2>\d{1,2})(?:st|nd|rd|th)?\b)"
    r"(?:,?\s+(?P<year>20\d\d))?", re.I)


def load_keys():
    path = HERE / "keys.env"
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                name, value = line.split("=", 1)
                value = value.strip().strip("\"'")
                if value and not os.environ.get(name.strip()):
                    os.environ[name.strip()] = value


def need(name):
    value = os.environ.get(name)
    if not value:
        sys.exit(f"Missing {name}. Add it to keys.env.")
    return value


def post_json(url, body, headers=None):
    request = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def search(spec, key):
    body = {"query": spec["query"], "search_depth": "basic", "max_results": 10,
            "topic": spec.get("topic", "general"), "time_range": "month"}
    if spec.get("domains"):
        body["include_domains"] = spec["domains"]
        # "prefer" ranks these sites higher but still returns news from elsewhere.
        body["include_domains_mode"] = spec.get("mode", "restrict")
    reply = post_json("https://api.tavily.com/search", body,
                      {"Authorization": f"Bearer {key}"})
    return reply.get("results", [])


def has(text, word):
    # Whole words only, so "AI" does not match "said". Allows a plural "s".
    return re.search(rf"(?<!\w){re.escape(word)}s?(?!\w)", text, re.I) is not None


def find_deadline(text, today):
    found = []
    for match in DEADLINE.finditer(text):
        name = (match["m1"] or match["m2"]).lower()[:3]
        month = [m[:3] for m in MONTHS].index(name) + 1
        try:
            day = date(int(match["year"] or today.year), month, int(match["d1"] or match["d2"]))
            # A January date read in December, with no year, means next January.
            if not match["year"] and (today - day).days > 180:
                day = day.replace(year=day.year + 1)
        except ValueError:
            continue
        found.append(day)
    return max(found) if found else None


# Dates that include a year, such as 25 Apr'26, 20 Dec 2026 or Nov 22 - 28, 2026.
DAY_FIRST = r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Z][a-z]{2,8})\.?,?\s*(?:'|’)?\s*(20\d\d|\d\d)\b(?!:)"
MONTH_FIRST = r"\b([A-Z][a-z]{2,8})\.?\s+(?:\d{1,2}\s*[-–]\s*)?(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)\b"
CLOSED = re.compile(r"applications? closed|registrations? (?:is |are |has |have )?(?:now )?closed|"
                    r"hackathon has ended|opportunity is not available", re.I)
REGISTER_BY = re.compile(r"(?:registration deadline|last date to register|registrations? closes?|"
                         r"applications? closes?|deadline to register)\D{0,40}?(?=\d|[A-Z][a-z]{2,8}\.? \d)", re.I)


def page_dates(text):
    """(position, date) for every full date in the text, in reading order."""
    short = [m[:3] for m in MONTHS]
    found = []
    for pattern, order in [(DAY_FIRST, (1, 2, 3)), (MONTH_FIRST, (2, 1, 3))]:
        for match in re.finditer(pattern, text):
            day, month, year = (match[i] for i in order)
            try:
                value = date(int(year) % 100 + 2000, short.index(month[:3].lower()) + 1, int(day))
            except ValueError:
                continue
            found.append((match.start(), value))
    return sorted(found)


def page_status(text, today):
    """'open', 'closed' or 'unknown', judged from a hackathon's own page."""
    dates = page_dates(text)
    # The first registration deadline is the page's own; later ones may be related listings.
    for label in REGISTER_BY.finditer(text):
        after = [d for position, d in dates if 0 <= position - label.end() <= 2]
        if after:
            return "open" if after[0] >= today else "closed"
    if CLOSED.search(text):
        return "closed"
    if dates:
        return "open" if max(d for _, d in dates) >= today else "closed"
    return "unknown"


def page_text(url):
    parts = urlsplit(url)
    if parts.netloc.endswith("unstop.com"):
        # Unstop's ordinary page is filled in by JavaScript; its AMP copy has the text.
        url = f"https://unstop.com{parts.path.rstrip('/').removesuffix('/amp')}/amp"
    request = urllib.request.Request(url, headers={"User-Agent": "hackathon-radar"})
    with urllib.request.urlopen(request, timeout=20) as response:
        page = response.read(2_000_000).decode("utf-8", "replace")
    page = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", page)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def check_pages(items, today):
    """Split into hackathons worth sending and ones whose page shows they are over."""
    keep, closed = [], []
    for item in items:
        try:
            status = page_status(page_text(item["url"]), today)
        except (OSError, ValueError):
            status = "unknown"
        item["unconfirmed"] = status == "unknown"
        (closed if status == "closed" else keep).append(item)
    return keep, closed


def is_run_by(company, title, url, text):
    """A passing mention is not enough: the company must appear to be running it."""
    if has(title, company) or has(url, company):
        return True
    name = re.escape(company)
    return re.search(rf"\b(?:organi[sz]ed|hosted|presented|conducted) by\s+(?:the\s+)?{name}\b"
                     rf"|\b{name}\s+presents\b", text, re.I) is not None


SCHOOL_ONLY = re.compile(r"\b(?:for|only) (?:high[- ])?school students\b|\bschool students only\b|\bK-?12\b", re.I)


def judge(result, config, today):
    """Return a scored item, or None if the result should be skipped."""
    title = " ".join(result.get("title", "").split())
    url = result.get("url", "")
    text = f"{title}. {result.get('content', '')}"
    if not title or not url.startswith("http"):
        return None
    if not any(has(text, w) for w in ["hackathon", "buildathon", "hack day"]):
        return None
    if any(has(title, w) for w in config["exclude_words"] + config["over_words"]):
        return None
    if not is_official(url, config) or any(has(title, w) for w in config["not_event_titles"]):
        return None
    if any(has(title, c) for c in config["other_cities"]) \
            and not (has(title, "Bengaluru") or has(title, "Bangalore")):
        return None
    years = [int(y) for y in re.findall(r"\b20\d\d\b", title)]
    if years and max(years) < today.year:
        return None

    if SCHOOL_ONLY.search(text):
        return None
    # "Google Meet" and "Google Form" are tools, not Google running the event.
    named = re.sub(r"Google (Meet|Forms?)", "", text)
    named_title = re.sub(r"Google (Meet|Forms?)", "", title)
    companies = [c for c in config["companies"] if is_run_by(c, named_title, url, named)]
    topics = [t for t in config["topics"] if has(text, t)]
    if not companies and not topics:
        return None

    hackathon = any(has(text, w) for w in ["hackathon", "buildathon", "hack day"])
    bengaluru = has(text, "Bengaluru") or has(text, "Bangalore")
    national = any(has(text, w) for w in ["India", "nationwide", "pan-India", "Bharat"])
    online = has(text, "online") or has(text, "virtual")
    if not (bengaluru or (hackathon and (national or (online and companies)))):
        return None

    deadline = find_deadline(text, today)
    if deadline and deadline < today:
        return None

    score = (3 if companies else 0) + min(len(topics), 3) + (3 if bengaluru else 0) \
        + (2 if hackathon else 0)
    closing = bool(deadline) and (deadline - today).days <= 7
    score += 3 if closing else 0
    if score < config["min_score"]:
        return None
    return {"title": title, "url": url, "score": score, "deadline": deadline,
            "closing": closing, "companies": companies, "bengaluru": bengaluru,
            "hackathon": hackathon}


def is_official(url, config):
    """True for a single hackathon's own page, not a news story or a list."""
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix("www.")
    path = parts.path.lower()

    def on(site):
        return host == site or host.endswith("." + site)

    if re.match(r"(blog|help|info|docs|support|news)\.", host) or "/blog" in path:
        return False
    if any(on(site) for site in ["devfolio.co", "devpost.com"]):
        # Each hackathon has its own subdomain, such as name.devfolio.co.
        return host.count(".") == 2
    if on("unstop.com"):
        return bool(re.match(r"/(hackathons|competitions)/[^/]+", path))
    if on("hackerearth.com"):
        return bool(re.match(r"/challenges?/hackathon/[^/]+", path))
    if on("hack2skill.com"):
        return "hack" in path or "hack" in host.split(".")[0].replace("hack2skill", "")
    return any(on(s) for s in config["organiser_sites"]) \
        and ("hack" in host + path or "buildathon" in host + path)


def company_searches(config, today):
    """One search per watched company, half of them each day, to save credits."""
    todays = list(config["watch"].items())[today.toordinal() % 2::2]
    return [{"query": f"{name} hackathon India registration", "mode": "prefer",
             "domains": [site] + config["platform_sites"]} for name, site in todays]


def follow_ups(results, config, seen):
    """Searches for the official page of hackathons that only showed up as news."""
    headlines = []
    for result in results:
        title = " ".join(result.get("title", "").split())
        if urlsplit(result.get("url", "")).netloc.endswith("github.com"):
            continue  # Code repositories, not announcements.
        if (is_official(result.get("url", ""), config)
                or not any(has(title, w) for w in ["hackathon", "buildathon"])
                or not any(has(title, c) for c in config["watch"])
                or any(has(title, w) for w in config["over_words"] + config["not_event_titles"])
                or any(same_story(title, other) for other in headlines + [s["title"] for s in seen])):
            continue
        headlines.append(title)
    sites = config["platform_sites"] + config["organiser_sites"]
    return [{"query": h[:300], "domains": sites} for h in headlines[:config["max_follow_ups"]]]


def url_key(url):
    parts = urlsplit(url)
    query = f"?{parts.query}" if parts.query and "utm_" not in parts.query else ""
    return parts.netloc.lower().removeprefix("www.") + parts.path.rstrip("/") + query


def same_story(a, b):
    # Social posts start with the account's name, which differs for the same news.
    prefix = r"^.*? on (?:X|Facebook|LinkedIn|Instagram): \W*"
    words_a, words_b = (set(re.findall(r"\w+", re.sub(prefix, "", t).lower())) for t in (a, b))
    shared = len(words_a & words_b)
    shorter = min(len(words_a), len(words_b))
    return shared >= 0.7 * len(words_a | words_b) or (shorter >= 8 and shared >= 0.8 * shorter)


def new_items(items, seen):
    """Highest score first, without repeats of each other or of earlier digests."""
    kept = []
    for item in sorted(items, key=lambda i: -i["score"]):
        if any(url_key(item["url"]) == url_key(other["url"])
               or same_story(item["title"], other["title"])
               for other in seen + kept):
            continue
        kept.append(item)
    return kept


def describe(item):
    title = re.sub(r"\s*[|·-]\s*(Devpost|Devfolio|Unstop|HackerEarth)\b.*$", "", item["title"])
    note = "\n(date not confirmed, check before applying)" if item.get("unconfirmed") else ""
    return f"{title}\n{item['url']}{note}"


def pick(items, config):
    """Split into top-company and other hackathons, each with its own limit."""
    top = [i for i in items if i["companies"]][:config["max_items_per_digest"]]
    other = [i for i in items if not i["companies"]][:config["max_other_per_digest"]]
    return top, other


def build_message(top, other, failures, today):
    head = f"Hackathons, {today:%d %b}: {len(top) + len(other)} new"
    if failures:
        head += f"\nWarning: {len(failures)} searches failed, so some may be missing."
    blocks = [head]
    for name, items in [("TOP COMPANIES", top), ("OTHER HACKATHONS", other)]:
        if items:
            blocks += [name] + [describe(i) for i in items]
    return blocks


def send(blocks):
    token, chat = need("TELEGRAM_BOT_TOKEN"), need("TELEGRAM_CHAT_ID")
    chunks = [""]
    for block in blocks:
        block = block[:3900]
        if len(chunks[-1]) + len(block) > 3900:
            chunks.append("")
        chunks[-1] += block + "\n\n"
    for chunk in chunks:
        if chunk.strip():
            post_json(f"https://api.telegram.org/bot{token}/sendMessage",
                      {"chat_id": chat, "text": chunk.strip(),
                       "link_preview_options": {"is_disabled": True}})


def show_chat_id():
    token = need("TELEGRAM_BOT_TOKEN")
    reply = post_json(f"https://api.telegram.org/bot{token}/getUpdates", {})
    chats = {u["message"]["chat"]["id"]: u["message"]["chat"].get("first_name", "")
             for u in reply.get("result", []) if "message" in u}
    if not chats:
        print("No messages yet. Send any message to your bot, then run this again.")
    for chat_id, name in chats.items():
        print(f"TELEGRAM_CHAT_ID={chat_id}   ({name})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="print the digest; send and remember nothing")
    parser.add_argument("--chat-id", action="store_true", help="find your Telegram chat ID")
    args = parser.parse_args()
    load_keys()
    if args.chat_id:
        return show_chat_id()

    config = json.loads((HERE / "config.json").read_text())
    today = datetime.now(IST).date()
    key = need("TAVILY_API_KEY")
    if not args.dry_run:
        need("TELEGRAM_BOT_TOKEN"), need("TELEGRAM_CHAT_ID")

    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else []
    oldest = str(today - timedelta(days=config["remember_days"]))
    seen = [s for s in seen if s["sent"] >= oldest]

    results, failures = [], []

    def run(specs):
        for spec in specs:
            try:
                results.extend(search(spec, key))
            except (urllib.error.URLError, TimeoutError, ValueError) as error:
                failures.append(spec["query"])
                print(f"Search failed: {spec['query']}: {error}", file=sys.stderr)

    searches = config["searches"] + company_searches(config, today)
    run(searches)
    extra = follow_ups(results, config, seen)
    run(extra)

    judged = [item for r in results if (item := judge(r, config, today))]
    fresh, closed = check_pages(new_items(judged, seen)[:40], today)
    top, other = pick(fresh, config)
    items = top + other

    blocks = build_message(top, other, failures, today)
    if args.dry_run:
        print("\n\n".join(blocks))
        print(f"\n({len(results)} results searched, {len(judged)} passed the filters, "
              f"{len(closed)} dropped as over)")
    else:
        send(blocks)
        seen += [{"url": i["url"], "title": i["title"], "sent": str(today)} for i in items + closed]
        SEEN_FILE.write_text(json.dumps(seen, indent=1))
        print(f"Sent {len(items)} new items.")
    if len(failures) == len(searches + extra):
        sys.exit("Every search failed.")


if __name__ == "__main__":
    main()
