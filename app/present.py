"""What the pages say about jobs and scores, worked out from the data. Nothing here changes anything."""
from collections import Counter
from datetime import timedelta
from itertools import groupby

from . import applications

BANDS = ((80, "top", "80 and over"), (60, "good", "60 to 79"), (40, "fair", "40 to 59"), (0, "low", "Under 40"))
SOON = 3  # days before closing when a job is marked as urgent
MOST_PAGES = 9  # more page links than this are shortened
GAP = 1.2  # space between the five marks, on the same scale as the score


def words(items):
    """'a', 'a and b', 'a, b and c'."""
    items = list(items)
    return ", ".join(items[:-1]) + " and " + items[-1] if len(items) > 1 else "".join(items)


def count(number, one, many=""):
    return f"{number} {one if number == 1 else many or one + 's'}"


def marks(match):
    """The five parts as boxes on a line 100 long: as wide as they count, filled as far as they were earned."""
    boxes, x = [], 0
    for part in match.parts:
        width = part.out_of - GAP
        boxes.append({"x": x + GAP / 2, "width": width, "got": round(width * part.points / part.out_of, 2)})
        x += part.out_of
    return boxes


def lost(match):
    """Where most of the missing points went."""
    missing = sorted(((p.out_of - p.points, p.name) for p in match.parts if p.points < p.out_of), reverse=True)
    if not missing:
        return "Full marks"
    return "Lost " + words(f"{points} on {name}" for points, name in missing[:2])


def band(score):
    return next(b for b in BANDS if score >= b[0])


def grouped(shown, found):
    """The jobs on this page under a heading for each band of scores. `found` is every page together."""
    totals = Counter(band(match.score)[1] for _, match in found)
    first = {}
    for job, match in found:
        first.setdefault(band(match.score)[1], job.id)
    groups = []
    for (_, slug, name), pairs in groupby(shown, key=lambda pair: band(pair[1].score)):
        pairs = list(pairs)
        groups.append({"slug": slug, "name": name, "total": totals[slug], "jobs": pairs,
                       "continued": pairs[0][0].id != first[slug]})
    return groups


def page_links(current, pages, link, found, per_page):
    """Every page with the scores it holds, or the nearby ones when there are many. None marks a jump."""
    numbers = range(1, pages + 1)
    if pages > MOST_PAGES:
        numbers = sorted({1, pages, *range(max(1, current - 2), min(pages, current + 2) + 1)})
    links, before = [], 0
    for n in numbers:
        if n > before + 1:
            links.append(None)
        part = found[(n - 1) * per_page:n * per_page]
        scores = [match.score for _, match in part if match]
        links.append({"number": n, "href": link(n), "here": n == current,
                      "scores": f"{scores[0]} to {scores[-1]}" if scores and scores[0] != scores[-1]
                      else str(scores[0]) if scores else ""})
        before = n
    return links


def wanted_most(found, limit=5):
    """The skills these jobs require most often that the profile does not have, with how many ask."""
    counts = Counter(gap.skill for _, match in found if match for gap in match.gaps if gap.required)
    return [(skill, n) for skill, n in sorted(counts.items(), key=lambda c: (-c[1], c[0].lower())) if n > 1][:limit]


def last_open(expires_at):
    """Sites store a closing date as midnight in UTC, so this is a UTC date. In Lagos time it would be a day late."""
    return (expires_at - timedelta(seconds=1)).date()


def closing(expires_at, today):
    """(words, urgent) for the last day a job accepts applications."""
    if expires_at is None:
        return "", False
    last = last_open(expires_at)
    left = (last - today).days
    date = f"{last.day} {last:%b}"  # never far away, so the year only adds noise
    if left < 0:
        return f"Closed {date}", False
    if left > SOON:
        return f"Closes {date}", False
    return f"Closes {('today', 'tomorrow')[left] if left < 2 else f'in {left} days'}, {date}", True


def next_dates(items, today, limit=6):
    """The days that matter in the applications still open, soonest first."""
    dates = []
    for a in items:
        if a.status in applications.WAITING and a.follow_up_on:
            dates.append({"on": a.follow_up_on, "what": "Follow up", "a": a, "late": a.follow_up_on <= today})
        elif a.status in ("draft", "approved") and a.job.expires_at:
            last = last_open(a.job.expires_at)
            if last >= today:
                dates.append({"on": last, "what": "Job closes", "a": a, "late": False})
    return sorted(dates, key=lambda d: d["on"])[:limit]
