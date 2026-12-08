"""Dan's link: a small JSON API so the owner's assistant (Dan, on the same server) can ask a
question and fetch the answer, without the Google sign-in.

Who can reach it: nobody from outside. The gate (oauth2-proxy) is the only public door and it
sends every path to sign-in first; Dan reaches the app through `danlink` in compose.yaml, a
proxy on a Docker network shared with Dan's container that passes on only `/dan/` paths and
blanks the gate's identity headers, so a caller there can never pose as a signed-in doctor.

What it asks for: the token in `DAN_LINK_TOKEN` (`Authorization: Bearer ...`, compared in
constant time). Unset, every `/dan/` path is a 404: the link is off. Every run is the
owner's (`OWNER_EMAIL`), so it shows in the owner's Library like any other, and it goes
through `web.start_question`, the same checks as the Ask page: the input limits, the daily
limit, the patient-details check, one active run per doctor, the app-wide cap.

The Gemini key: Dan sends the owner's own free key with each question (`X-Gemini-Key`). As
with the cookie key, it is held in memory for that run's thread only and never written to
the database, a log or a file.

Logs: fixed kinds, run ids and counts only; never a question, a key or a token.
"""

import hmac
import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, SecretStr

from pubmedgemini import library as lib
from pubmedgemini.answer_pdf import paper_html, pdf_name, render_pdf
from pubmedgemini.identity import User, find_user
from pubmedgemini.keycookie import normalise_key
from pubmedgemini.runs import RunView, get_run
from pubmedgemini.web import (
    RUN_ID,
    RUN_NOT_FOUND,
    STATUS_WORDS,
    NotReady,
    Started,
    _outcome_line,
    start_question,
)
from pubmedgemini.writer.answer import AnswerInvalid

log = logging.getLogger("pubmedgemini.danlink")

PREFIX = "/dan/v1"
OFF = "Dan's link is off."
BAD_TOKEN = "Wrong or missing token."
NO_OWNER = "The owner's account is not set up yet."
BAD_KEY = "That does not look like a Gemini key."
NOT_READY = "The app is starting. Try again in a minute."
NO_ANSWER = "This question has no answer to show (yet)."
ACTIVE = ("queued", "running")


class DanError(Exception):
    def __init__(self, status: int, kind: str, message: str):
        super().__init__(kind)
        self.status, self.kind, self.message = status, kind, message


def _token_ok(given: str | None, expected: SecretStr) -> bool:
    if not given or not given.startswith("Bearer "):
        return False
    return hmac.compare_digest(given[len("Bearer "):].strip().encode("utf-8"),
                               expected.get_secret_value().encode("utf-8"))


def dan_owner(request: Request,
              authorization: Annotated[str | None, Header()] = None) -> User:
    """FastAPI dependency for every route here: the link is on, the token matches, the app is
    ready; then the owner's user row."""
    state = request.app.state
    expected = state.settings.dan_link_token
    if expected is None:
        raise DanError(404, "off", OFF)
    if not _token_ok(authorization, expected):
        log.info("dan kind=refused reason=token")
        raise DanError(401, "token", BAD_TOKEN)
    try:
        state.ensure_ready()
    except NotReady:
        raise DanError(503, "not_ready", NOT_READY) from None
    user = find_user(state.pool, state.settings.owner_email)
    if user is None:
        raise DanError(503, "no_owner", NO_OWNER)
    return user


Owner = Annotated[User, Depends(dan_owner)]
router = APIRouter(prefix=PREFIX)


class Ask(BaseModel):
    question: str


def _run(request: Request, user: User, run_id: str) -> RunView:
    v = None
    if RUN_ID.fullmatch(run_id):
        v = get_run(request.app.state.pool, uuid.UUID(run_id), user.id)
    if v is None:
        raise DanError(404, "not_found", RUN_NOT_FOUND)
    return v


def run_summary(request: Request, v: RunView) -> dict[str, Any]:
    """What Dan needs to follow a run: its state, its latest step, and how it ended."""
    active = v.status in ACTIVE
    return {
        "run_id": str(v.id),
        "status": v.status,
        "status_word": STATUS_WORDS.get(v.status, v.status),
        "finished": not active,
        "error_kind": v.error_kind,
        "step": v.lines[-1] if v.lines else None,
        "steps": len(v.lines),
        "searches": len(v.searches),
        "selected": len(v.selected),
        "has_answer": v.answer is not None,
        "outcome": None if active else _outcome_line(request, v),
        "page": f"/runs/{v.id}",
    }


@router.post("/runs")
def ask(request: Request, user: Owner, body: Ask,
        x_gemini_key: Annotated[str | None, Header()] = None):
    raw = normalise_key(x_gemini_key or "")
    if raw is None:
        log.info("dan kind=refused reason=key")
        raise DanError(400, "key", BAD_KEY)
    out = start_question(request.app.state, user, SecretStr(raw), body.question)
    if isinstance(out, Started):
        log.info("dan kind=started run_id=%s", out.run_id)
        return JSONResponse({"run_id": str(out.run_id), "status": "queued",
                             "page": f"/runs/{out.run_id}"}, status_code=202)
    found = [{"label": label, "count": n} for label, n in (out.found or [])]
    return JSONResponse({"error": out.kind, "message": out.message, "found": found,
                         "page": out.link}, status_code=out.status)


@router.get("/runs/{run_id}")
def status(request: Request, user: Owner, run_id: str):
    return JSONResponse(run_summary(request, _run(request, user, run_id)),
                        headers={"cache-control": "no-store"})


@router.get("/runs/{run_id}/text")
def text(request: Request, user: Owner, run_id: str):
    """The finished answer as plain text, as the Library's Copy gives it."""
    v = _run(request, user, run_id)
    out = None
    if v.answer is not None and v.status not in lib.ACTIVE:
        out = lib.copy_text(v.question, v.answer)
    if out is None:
        raise DanError(404, "no_answer", NO_ANSWER)
    return Response(out, media_type="text/plain; charset=utf-8",
                    headers={"cache-control": "no-store"})


@router.get("/runs/{run_id}/pdf")
def pdf(request: Request, user: Owner, run_id: str):
    """The finished answer as the same PDF the run page gives (F8)."""
    v = _run(request, user, run_id)
    html = None
    try:
        html = paper_html(v)
    except AnswerInvalid as exc:
        log.warning("dan pdf answer kind=%s", exc.kind)
    if html is None:
        raise DanError(404, "no_answer", NO_ANSWER)
    when = v.finished_at or v.created_at
    name = pdf_name(v.question, when.date().isoformat())
    return Response(render_pdf(html), media_type="application/pdf", headers={
        "content-disposition": f'attachment; filename="{name}"', "cache-control": "no-store"})


def register(app: FastAPI) -> None:
    app.include_router(router)

    @app.exception_handler(DanError)
    def dan_error(request: Request, exc: DanError):
        return JSONResponse({"error": exc.kind, "message": exc.message},
                            status_code=exc.status)
