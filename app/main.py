import os
import secrets
import contextlib
import datetime as dt
from pathlib import Path
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates
from .db import init_db
from . import service as svc
from .mcp_server import mcp

init_db()
mcp_app = mcp.streamable_http_app()  # must be created before the lifespan below uses session_manager


@contextlib.asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan)
templates = Jinja2Templates(directory=str(Path(__file__).parent.parent / "templates"))
templates.env.filters["inr"] = svc.inr
templates.env.globals["BUSINESS_NAME"] = svc.BUSINESS_NAME
templates.env.globals["BASE_URL"] = svc.BASE_URL


# ---------- auth: one owner, identified by a secret token stored in a cookie ----------
def is_owner(request: Request) -> bool:
    c = request.cookies.get("owner", "")
    return secrets.compare_digest(c, svc.OWNER_TOKEN)


def require_owner(request: Request):
    if not is_owner(request):
        raise HTTPException(status_code=401, detail="Open your private login link (ask Claude for the edit link).")


@app.get("/login/{token}")
def login(token: str, next: str = "/dashboard"):
    if not secrets.compare_digest(token, svc.OWNER_TOKEN):
        raise HTTPException(404)
    if not next.startswith("/"):
        next = "/dashboard"
    r = RedirectResponse(next, status_code=303)
    r.set_cookie("owner", token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30,
                 secure=svc.BASE_URL.startswith("https"))
    return r


# ---------- owner dashboard ----------
@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(request, "home.html", {})


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):
    require_owner(request)
    return templates.TemplateResponse(request, "dashboard.html", {"proposals": svc.list_proposals(), "links": svc.links})


@app.get("/edit/{pid}", response_class=HTMLResponse)
def edit_page(request: Request, pid: int):
    require_owner(request)
    p = svc.get_proposal(pid)
    if not p:
        raise HTTPException(404)
    return templates.TemplateResponse(request, "edit.html", {"p": p, "links": svc.links(p), "error": request.query_params.get("error")})


@app.post("/edit/{pid}")
async def edit_save(request: Request, pid: int):
    require_owner(request)
    f = await request.form()
    items = []
    for phase, desc, qty, price in zip(f.getlist("phase"), f.getlist("description"),
                                       f.getlist("quantity"), f.getlist("unit_price")):
        if desc.strip():
            items.append({"phase": phase or "Work", "description": desc,
                          "quantity": float(qty or 1), "unit_price": float(price or 0)})
    try:
        svc.update_proposal(
            pid, f["client_name"], f["title"], f["intro"], f["terms"],
            dt.date.fromisoformat(f["valid_until"]), items,
        )
    except ValueError as e:
        return RedirectResponse(f"/edit/{pid}?error={e}", status_code=303)
    return RedirectResponse(f"/edit/{pid}", status_code=303)


@app.post("/delete/{pid}")
def delete(request: Request, pid: int):
    require_owner(request)
    svc.delete_proposal(pid)
    return RedirectResponse("/dashboard", status_code=303)


# ---------- public client page ----------
@app.get("/p/{public_id}", response_class=HTMLResponse)
def public_page(request: Request, public_id: str):
    p = svc.get_by_public_id(public_id)
    if not p:
        raise HTTPException(404, "Proposal not found")
    if not is_owner(request):  # the contractor previewing their own link shouldn't count as a view
        svc.record_view(public_id)
        p = svc.get_by_public_id(public_id)
    phases: dict[str, list] = {}
    for it in p.items:
        phases.setdefault(it.phase, []).append(it)
    expired = p.valid_until < dt.date.today() and p.status not in ("accepted",)
    return templates.TemplateResponse(request, "public.html", {
        "p": p, "phases": phases, "expired": expired, "error": request.query_params.get("error")})


@app.post("/p/{public_id}/accept")
def public_accept(public_id: str, signed_name: str = Form(...), agree: str = Form(None)):
    if not agree or len(signed_name.strip()) < 2:
        return RedirectResponse(f"/p/{public_id}?error=Please type your full name and tick the box.", status_code=303)
    try:
        svc.accept(public_id, signed_name)
    except ValueError as e:
        return RedirectResponse(f"/p/{public_id}?error={e}", status_code=303)
    return RedirectResponse(f"/p/{public_id}", status_code=303)


@app.post("/p/{public_id}/decline")
def public_decline(public_id: str, reason: str = Form("")):
    try:
        svc.decline(public_id, reason)
    except ValueError as e:
        return RedirectResponse(f"/p/{public_id}?error={e}", status_code=303)
    return RedirectResponse(f"/p/{public_id}", status_code=303)


@app.get("/healthz", response_class=PlainTextResponse)
def health():
    return "ok"


# ---------- MCP endpoint: /mcp/<token> ----------
# Claude's connector URL contains the secret token. We check it, then pass the request on to the MCP app.
class McpTokenGate:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/mcp/"):
            token = scope["path"].split("/")[2]
            if not secrets.compare_digest(token, svc.OWNER_TOKEN):
                res = PlainTextResponse("Not found", status_code=404)
                return await res(scope, receive, send)
            scope = dict(scope, path="/mcp", raw_path=b"/mcp")
            return await mcp_app(scope, receive, send)
        return await self.inner(scope, receive, send)


app = McpTokenGate(app)
