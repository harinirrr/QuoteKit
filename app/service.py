"""All business logic lives here. Both Claude (MCP) and the web pages call these
functions, so behaviour is identical no matter who makes the change."""
import os
import secrets
import datetime as dt
import httpx
from sqlalchemy import select
from .db import Proposal, Item, Event, SessionLocal

BASE_URL = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
OWNER_TOKEN = os.getenv("OWNER_TOKEN", "dev-token")
BUSINESS_NAME = os.getenv("BUSINESS_NAME", "Your Renovation Co.")


def inr(paise: int) -> str:
    """Format paise as Indian-grouped rupees: 420000_00 -> ₹4,20,000"""
    n = round(paise / 100)
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups + [tail])
    return ("-" if n < 0 else "") + "₹" + s


def links(p: Proposal) -> dict:
    return {
        "edit_link": f"{BASE_URL}/login/{OWNER_TOKEN}?next=/edit/{p.id}",
        "client_link": f"{BASE_URL}/p/{p.public_id}",
    }


def log(db, p: Proposal, type_: str, meta: dict | None = None):
    p.events.append(Event(type=type_, meta=meta))


def _set_items(p: Proposal, items: list[dict]):
    p.items.clear()
    for pos, it in enumerate(items):
        p.items.append(
            Item(
                position=pos,
                phase=(it.get("phase") or "Work").strip(),
                description=it["description"].strip(),
                quantity=float(it.get("quantity", 1)),
                # Claude/humans give rupees; we store paise (integers) to avoid float bugs
                unit_price_paise=round(float(it["unit_price"]) * 100),
            )
        )


def create_proposal(client_name, title, items, intro="", terms="", valid_days=14) -> Proposal:
    with SessionLocal() as db:
        p = Proposal(
            public_id=secrets.token_urlsafe(9),
            client_name=client_name.strip(),
            title=title.strip(),
            intro=intro,
            terms=terms,
            valid_until=dt.date.today() + dt.timedelta(days=valid_days),
        )
        _set_items(p, items)
        log(db, p, "created")
        db.add(p)
        db.commit()
        return p


def get_proposal(pid: int) -> Proposal | None:
    with SessionLocal() as db:
        return db.get(Proposal, pid)


def get_by_public_id(public_id: str) -> Proposal | None:
    with SessionLocal() as db:
        return db.scalar(select(Proposal).where(Proposal.public_id == public_id))


def list_proposals(status: str | None = None) -> list[Proposal]:
    with SessionLocal() as db:
        q = select(Proposal).order_by(Proposal.created_at.desc())
        if status:
            q = q.where(Proposal.status == status)
        return list(db.scalars(q))


def update_proposal(pid, client_name=None, title=None, intro=None, terms=None,
                    valid_until=None, items=None) -> Proposal:
    with SessionLocal() as db:
        p = db.get(Proposal, pid)
        if p is None:
            raise ValueError("Proposal not found")
        if p.status == "accepted":
            raise ValueError("This proposal was already accepted and is locked. Create a new one instead.")
        if client_name is not None: p.client_name = client_name.strip()
        if title is not None: p.title = title.strip()
        if intro is not None: p.intro = intro
        if terms is not None: p.terms = terms
        if valid_until is not None: p.valid_until = valid_until
        if items is not None: _set_items(p, items)
        log(db, p, "edited")
        db.commit()
        return p


def delete_proposal(pid: int):
    with SessionLocal() as db:
        p = db.get(Proposal, pid)
        if p:
            db.delete(p)
            db.commit()


def record_view(public_id: str):
    with SessionLocal() as db:
        p = db.scalar(select(Proposal).where(Proposal.public_id == public_id))
        if not p or p.status in ("accepted", "declined"):
            return
        # ignore rapid refreshes: only log a view if the last one was >10 min ago
        last = [e for e in p.events if e.type == "viewed"]
        if last and (now_utc() - last[-1].at) < dt.timedelta(minutes=10):
            return
        first = not last
        log(db, p, "viewed")
        if p.status == "new":
            p.status = "viewed"
        db.commit()
    if first:
        notify(f"{p.client_name} just opened your proposal", f"“{p.title}” ({inr(p.total_paise)}) was opened by the client.")


def accept(public_id: str, signed_name: str):
    with SessionLocal() as db:
        p = db.scalar(select(Proposal).where(Proposal.public_id == public_id))
        if not p or p.status in ("accepted", "declined"):
            raise ValueError("This proposal can no longer be changed.")
        if p.valid_until < dt.date.today():
            raise ValueError("This proposal has expired.")
        p.status, p.signed_name, p.accepted_at = "accepted", signed_name.strip(), now_utc()
        log(db, p, "accepted", {"signed_name": p.signed_name})
        db.commit()
    notify(f"🎉 {p.client_name} accepted your proposal", f"“{p.title}” for {inr(p.total_paise)} was accepted and signed by {p.signed_name}.")


def decline(public_id: str, reason: str = ""):
    with SessionLocal() as db:
        p = db.scalar(select(Proposal).where(Proposal.public_id == public_id))
        if not p or p.status in ("accepted", "declined"):
            raise ValueError("This proposal can no longer be changed.")
        p.status, p.decline_reason = "declined", reason.strip() or None
        log(db, p, "declined", {"reason": p.decline_reason})
        db.commit()
    notify(f"{p.client_name} declined your proposal", f"Reason: {reason or 'none given'}")


def now_utc():
    return dt.datetime.utcnow()


def notify(subject: str, body: str):
    """Optional email via Resend. Silently skipped if not configured. Never crashes the request."""
    key, to = os.getenv("RESEND_API_KEY"), os.getenv("NOTIFY_EMAIL")
    if not key or not to:
        return
    try:
        httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {key}"},
            json={"from": "Quotes <onboarding@resend.dev>", "to": [to], "subject": subject, "text": body},
            timeout=8,
        )
    except Exception as e:  # noqa
        print("email failed:", e)


def summary(p: Proposal) -> dict:
    return {
        "id": p.id,
        "client": p.client_name,
        "title": p.title,
        "status": p.status,
        "total": inr(p.total_paise),
        "valid_until": p.valid_until.isoformat(),
        **links(p),
    }
