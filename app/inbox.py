"""Finds the answers to applications in the user's Gmail and says what each one looks like. Plain rules, no AI.

Only mail about a job the user applied to is kept, and only its first words. Nothing in an email is ever obeyed:
it is shown as text, and every change that matters waits for the user to confirm it."""
import base64
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from email.utils import parseaddr
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.orm import joinedload

from . import gmail
from .applications import WAITING, timezone_name
from .collect import COMPANY_ENDINGS, claim
from .db import utcnow
from .how_to_apply import FREE_MAIL, MONEY
from .models import Application, ApplicationEvent, Reply, SourceState
from .text import key, plain

EVERY = SimpleNamespace(name="gmail", min_interval=timedelta(minutes=14))
AT_ONCE = SimpleNamespace(name="gmail", min_interval=timedelta(seconds=20))
MOST_APPLICATIONS, MOST_MESSAGES = 60, 20
EXCERPT = 700

# Companies answer through these, so the sender's address says nothing about the company.
HIRING = re.compile(r"@(?:[\w-]+\.)*(?:greenhouse(?:-mail)?\.io|lever\.co|ashbyhq\.com|workable(?:mail)?\.com|bamboohr\.com|smartrecruiters\.com"
                    r"|myworkday(?:jobs)?\.com|seamlesshr\.com|testgorilla\.com|zohorecruit\.com|breezy\.hr|recruitee\.com|teamtailor(?:-mail)?\.com"
                    r"|jobvite\.com|icims\.com|hackerrank\w*\.com|codility\.com|calendly\.com)$", re.I)
ALERTS = re.compile(r"@(?:[\w-]+\.)*(?:myjobmag\.\w+|jobicy\.com|remotive\.\w+|jobberman\.com|indeed\.com|glassdoor\.com|ngcareers\.com|linkedin\.com)$", re.I)
ABOUT_APPLYING = re.compile(r"\b(?:application|applied|applying|applicants?|candidates?|interview|assessment|recruit\w*|vacancy|position|role|cv|resume)\b", re.I)
BOUNCE = re.compile(r"^(?:mailer-daemon|postmaster)@", re.I)

IF_CHOSEN = r"(?:if (?:you are |you['’]re |your application is |your profile is )?(?:shortlisted|selected|successful|considered)|only (?:shortlisted|successful|qualified)|should (?:your|you)\b|shortlisted candidates)"
KINDS = (  # the first that fits, so the order matters
    ("offer", r"\b(?:pleased|happy|delighted|excited|glad) to (?:extend|make|offer)\b[^.]{0,60}\b(?:offer|position|role|job|employment)\b|\boffer of employment\b|\b(?:your|the attached|formal) offer letter\b|\bjob offer\b"),
    ("rejection", r"\bunfortunately\b|\bregret to (?:inform|tell|advise)\b|\bnot (?:be )?(?:moving|proceed\w*|progress\w*|going|taking)\b[^.]{0,40}\b(?:forward|further|application|ahead)\b"
                  r"|\b(?:not been|not be|wasn['’]t|was not|were not) (?:successful|selected|shortlisted)\b|\bunsuccessful\b|\b(?:other|another|different) (?:candidates?|applicants?)\b|\bposition has (?:now |already )?been filled\b"
                  r"|\bdecided (?:not to|to move forward with other|to pursue other)\b"),
    ("received", rf"\b(?:received your (?:application|cv|resume|interest|submission)|(?:application|cv|resume) (?:has been|was) (?:successfully )?(?:received|submitted)|(?:thank you|thanks) for (?:applying|your (?:application|interest)))\b"),
    ("assessment", r"\b(?:assessment|aptitude test|online test|technical test|coding (?:test|challenge|exercise)|take.home|test link|case study)\b"),
    ("interview", r"\binterview\b|\b(?:schedule|book|arrange|set up|have) (?:a |an )?(?:\w+ ){0,2}(?:call|chat|meeting|conversation)\b|\b(?:your|you are) availab(?:le|ility)\b|\bmeet with (?:you|our|the)\b"),
)
KINDS = tuple((kind, re.compile(pattern, re.I)) for kind, pattern in KINDS)
INVITED = re.compile(r"\b(?:invite|invited|invitation|schedule|book|availab\w+|slot|tomorrow|link|complete|join)\b", re.I)
# What to suggest, as a status an application can move to.
SUGGESTS = {"offer": "offer", "rejection": "rejected", "interview": "interview", "assessment": "interview", "bounced": "approved"}


@dataclass(frozen=True)
class Mail:
    id: str
    thread: str
    reference: str
    name: str
    sender: str
    subject: str
    body: str
    at: datetime
    bulk: bool  # sent to a list, as job alerts are
    mine: bool


def _text(part):
    """The words of an email: the plain version when there is one."""
    kind, data = part.get("mimeType", ""), part.get("body", {}).get("data", "")
    if kind in ("text/plain", "text/html") and data and not part.get("filename"):
        words = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
        return kind, plain(words) if kind == "text/html" else words.replace("\r\n", "\n").strip()
    found = [_text(p) for p in part.get("parts", [])]
    return next((f for f in found if f[0] == "text/plain" and f[1]), next((f for f in found if f[1]), ("", "")))


def _own_words(body):
    """Without the older emails quoted below."""
    body = re.split(r"\n\s*(?:On\b[^\n]{5,200}\n?[^\n]{0,80}\bwrote:|-{2,}\s*Original Message\s*-{2,}|From: [^\n]+\n(?:Sent|Date): )", "\n" + body, maxsplit=1)[0]
    return "\n".join(line for line in body.split("\n") if not line.startswith(">")).strip()


def read_mail(message, mine):
    headers = {h["name"].lower(): h["value"] for h in message["payload"].get("headers", [])}
    name, sender = parseaddr(headers.get("from", ""))
    return Mail(
        id=message["id"], thread=message["threadId"], reference=headers.get("message-id", "")[:500], name=name[:200], sender=sender.lower()[:200],
        subject=re.sub(r"\s+", " ", headers.get("subject", "")).strip()[:600], body=_own_words(_text(message["payload"])[1])[:20_000],
        at=datetime.fromtimestamp(int(message["internalDate"]) / 1000, timezone.utc), bulk="list-unsubscribe" in headers,
        mine=sender.lower() == mine or bool({"SENT", "DRAFT"} & set(message.get("labelIds", []))))


def kind_of(mail):
    if BOUNCE.match(mail.sender):
        return "bounced"
    text = f"{mail.subject}\n{mail.body[:4000]}"
    for kind, pattern in KINDS:
        if pattern.search(text):
            # "Thank you for applying. We would like to invite you to an interview" is more than a receipt.
            if kind == "received":
                sure = "\n".join(s for s in re.split(r"(?<=[.!?])\s+|\n", text) if not re.search(IF_CHOSEN, s, re.I))
                better = next((k for k, p in KINDS if k in ("assessment", "interview") and any(
                    p.search(s) and INVITED.search(s) for s in re.split(r"(?<=[.!?])\s+|\n", sure))), None)
                return better or kind
            return kind
    return "answer"


def company_words(company):
    words = " ".join(COMPANY_ENDINGS.sub(" ", key(company)).split())
    return words if len(words) > 3 else ""


def _domain(application):
    """The company's own domain, when the application went to it."""
    first = application.send_to.split(",")[0].strip()
    return "" if not first or FREE_MAIL.search(first) else first.split("@")[1]


def _belongs(mail, application):
    """How surely this email is about that application. Nothing means it is not."""
    if application.gmail_thread and mail.thread == application.gmail_thread:
        return 100
    if application.applied_on and mail.at.date() < application.applied_on - timedelta(days=1):
        return 0
    head, text = key(f"{mail.name} {mail.subject}"), key(f"{mail.name} {mail.subject} {mail.body[:6000]}")
    company, domain = company_words(application.job.company), _domain(application)
    named = bool(company) and re.search(rf"\b{re.escape(company)}\b", text) is not None
    title = 3 if key(application.job.title) in text else 0
    if ALERTS.search(mail.sender) or BOUNCE.match(mail.sender):
        return 0
    if application.send_to and mail.sender in application.send_to.split(", "):
        return 30 + title
    if domain and (mail.sender.split("@")[-1] == domain or mail.sender.endswith("." + domain)):
        return 20 + title if ABOUT_APPLYING.search(f"{mail.subject} {mail.body[:3000]}") else 0
    if not named or not ABOUT_APPLYING.search(f"{mail.subject} {mail.body[:3000]}"):
        return 0
    if HIRING.search(mail.sender):
        return 15 + title
    if mail.bulk:
        return 0
    return 8 + title if title or re.search(rf"\b{re.escape(company)}\b", head) else 0


def owner(mail, waiting):
    scored = [(_belongs(mail, a), a.applied_on or datetime.min.date(), a.id, a) for a in waiting]
    best = max(scored, key=lambda s: s[:3], default=None)
    return best[3] if best and best[0] else None


def _search(application, since):
    company, domain = company_words(application.job.company), _domain(application)
    who = [f"from:{domain}"] if domain else [f"from:{application.send_to.split(',')[0]}"] if application.send_to else []
    who += [f'"{company}"'] if company else []
    return f"after:{int(since.timestamp())} -in:sent -in:drafts -in:chats {{{' '.join(who)}}}" if who else ""


_not_about_it = set()  # looked at before in this run of the program


def check(session, now=None, every=EVERY):
    """Look once. Returns how many new answers were found, or None when it is not time or nothing is connected."""
    mine, now = gmail.address(), now or utcnow()
    if not mine or not claim(session, every, now):
        return None
    try:
        found = _look(session, mine)
        values = {"last_success_at": now, "last_error": "", "last_received": found}
    except gmail.GmailError as error:
        session.rollback()
        found, values = 0, {"last_error": str(error)[:500]}
    session.execute(update(SourceState).where(SourceState.source == EVERY.name).values(**values))
    session.commit()
    return found


def _look(session, mine):
    waiting = session.scalars(select(Application).options(joinedload(Application.job)).where(Application.status.in_(WAITING))
                              .order_by(Application.applied_on.desc()).limit(MOST_APPLICATIONS)).unique().all()
    state = session.get(SourceState, EVERY.name, populate_existing=True)
    known = set(session.scalars(select(Reply.gmail_id)))
    session.commit()  # Gmail takes a while, so never keep the database busy meanwhile
    messages = {}
    for a in waiting:
        if a.gmail_thread:
            try:
                for message in gmail.call("GET", f"threads/{a.gmail_thread}", params={"format": "full"}).get("messages", []):
                    messages[message["id"]] = message
            except gmail.GmailError as error:
                if "no longer has" not in str(error):  # the user may have deleted the conversation
                    raise
        since = datetime.combine(a.applied_on, time(), ZoneInfo(timezone_name()))
        if state.last_success_at and a.gmail_thread:
            since = max(since, state.last_success_at - timedelta(days=2))
        query = _search(a, since)
        for item in gmail.call("GET", "messages", params={"q": query, "maxResults": MOST_MESSAGES}).get("messages", []) if query else []:
            if item["id"] not in messages and item["id"] not in known | _not_about_it:
                messages[item["id"]] = gmail.call("GET", f"messages/{item['id']}", params={"format": "full"})
    found = 0
    for message in messages.values():
        if message["id"] in known | _not_about_it:
            continue
        mail = read_mail(message, mine)
        a = None if mail.mine else owner(mail, waiting)
        if a is None:
            _not_about_it.add(mail.id)
            continue
        kind = kind_of(mail)
        session.add(Reply(application_id=a.id, gmail_id=mail.id, gmail_thread=mail.thread, gmail_reference=mail.reference,
                          sender=(f"{mail.name} <{mail.sender}>" if mail.name else mail.sender)[:300], subject=mail.subject,
                          excerpt=mail.body[:EXCERPT], kind=kind, state="done" if kind == "received" else "new", received_at=mail.at))
        if kind == "received":  # the one thing that is safe to write down without asking
            session.add(ApplicationEvent(application_id=a.id, kind="received", note=mail.name or mail.sender, at=mail.at))
        found += kind != "received"
    session.commit()
    return found


def asks_for_money(reply):
    return bool(MONEY.search(reply.excerpt))
