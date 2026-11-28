"""The 'plug' between Claude and the app. Claude reads these descriptions to decide
what to call, so they are written as instructions to Claude."""
import datetime as dt
from pydantic import BaseModel, Field
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from . import service as svc

mcp = FastMCP(
    "RenovationQuotes",
    instructions=(
        "You help a renovation contractor / interior designer create client-ready quotes. "
        "NEVER invent prices. Only use rupee amounts the user stated. If the user gave only a total budget, "
        "propose a phase breakdown that adds up to it and clearly tell the user these splits are your suggestion "
        "so they can confirm or edit. Always show the user both links after creating or updating a quote."
    ),
    stateless_http=True,
    json_response=True,
    streamable_http_path="/mcp",
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


class LineItem(BaseModel):
    phase: str = Field(description="Work phase, e.g. 'Demolition', 'Carpentry', 'Electrical', 'Painting'")
    description: str = Field(description="What is being done, e.g. 'Modular kitchen - 10ft L-shape, BWR ply'")
    quantity: float = Field(default=1, description="Quantity (sq ft, running ft, units). Use 1 for lump-sum work.")
    unit_price: float = Field(description="Price per unit in RUPEES (not lakhs). 4 lakh = 400000.")


@mcp.tool()
def create_proposal(
    client_name: str,
    title: str,
    items: list[LineItem],
    intro: str = "",
    terms: str = "",
    valid_days: int = 14,
) -> dict:
    """Create a new renovation quote for a client. Returns the total, an edit_link for the contractor
    and a client_link to send the client (e.g. over WhatsApp). Group items by phase. Use ONLY prices the user
    provided; ask them if any price is missing. Put payment milestones (e.g. 50% upfront, 30% on carpentry
    completion, 20% on handover) in `terms`. `intro` is a short friendly paragraph addressed to the client."""
    p = svc.create_proposal(client_name, title, [i.model_dump() for i in items], intro, terms, valid_days)
    return {"message": "Proposal created. Share client_link with the client.", **svc.summary(p)}


@mcp.tool()
def update_proposal(
    proposal_id: int,
    client_name: str | None = None,
    title: str | None = None,
    intro: str | None = None,
    terms: str | None = None,
    valid_days_from_today: int | None = None,
    items: list[LineItem] | None = None,
) -> dict:
    """Edit an existing proposal. Only pass the fields that change. If you pass `items`, it REPLACES all
    line items, so include the full list. Accepted proposals are locked and cannot be edited."""
    valid_until = (dt.date.today() + dt.timedelta(days=valid_days_from_today)) if valid_days_from_today else None
    try:
        p = svc.update_proposal(
            proposal_id, client_name, title, intro, terms, valid_until,
            [i.model_dump() for i in items] if items is not None else None,
        )
    except ValueError as e:
        return {"error": str(e)}
    return {"message": "Proposal updated.", **svc.summary(p)}


@mcp.tool()
def list_proposals(status: str | None = None) -> list[dict]:
    """List the contractor's proposals, newest first. Optional status filter: new (not opened yet),
    viewed (client opened it), accepted, declined. Use this to answer 'who has not replied yet?'"""
    return [svc.summary(p) for p in svc.list_proposals(status)]


@mcp.tool()
def get_proposal(proposal_id: int) -> dict:
    """Get full details of one proposal including line items, total and the activity timeline
    (created, edited, viewed by client, accepted/declined with signed name and time).
    Use this to answer 'did Priya open it?' or 'what did we quote for the kitchen?'"""
    p = svc.get_proposal(proposal_id)
    if not p:
        return {"error": "Proposal not found"}
    return {
        **svc.summary(p),
        "intro": p.intro,
        "terms": p.terms,
        "signed_name": p.signed_name,
        "decline_reason": p.decline_reason,
        "items": [
            {"phase": i.phase, "description": i.description, "quantity": i.quantity,
             "unit_price": svc.inr(i.unit_price_paise), "line_total": svc.inr(i.line_total_paise)}
            for i in p.items
        ],
        "activity": [{"event": e.type, "at_utc": e.at.isoformat(timespec="minutes"), **(e.meta or {})} for e in p.events],
    }
