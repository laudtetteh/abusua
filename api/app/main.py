"""FastAPI boundary for synthetic tenant reads."""

import os
import hashlib
import hmac
from typing import Dict, List

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text

from app.auth_context import AuthContext, AuthError, fastapi_context, synthetic_identity_store


DATABASE_URL = os.environ["DATABASE_URL"]
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
app = FastAPI(title="Community Ops Platform Spike", version="0.1.0")
identity_store = synthetic_identity_store()
APP_CONTEXT_SECRET = os.environ["APP_CONTEXT_SECRET"]
if not APP_CONTEXT_SECRET or not APP_CONTEXT_SECRET.strip():
    raise RuntimeError("APP_CONTEXT_SECRET must contain non-whitespace characters")


def context_proof(tenant_id: str, actor_id: str) -> str:
    return hmac.new(
        APP_CONTEXT_SECRET.encode(),
        f"{tenant_id}:{actor_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
SYNTHETIC_SESSION_TOKENS = {
    "a_m_admin": identity_store.issue_session(
        "u_methodist_admin", "a_m_admin", "t_methodist", token="synthetic-session-methodist"
    ),
    "a_p_branch_a": identity_store.issue_session(
        "u_pentecostal_lead", "a_p_branch_a", "t_pentecostal", token="synthetic-session-branch-a"
    ),
    "a_c_admin": identity_store.issue_session(
        "u_association_admin", "a_c_admin", "t_association", token="synthetic-session-association"
    ),
}


@app.exception_handler(AuthError)
def auth_error(_: Request, error: AuthError) -> JSONResponse:
    """Return uniform authentication and authorization failures."""

    return JSONResponse(
        status_code=error.status_code,
        content={"error": error.error_code, "detail": error.detail},
        headers={"WWW-Authenticate": "Bearer"} if error.status_code == 401 else None,
    )


@app.get("/health")
def health() -> Dict[str, str]:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/spike/people")
def people(context: AuthContext = Depends(fastapi_context(identity_store))) -> List[Dict[str, str]]:
    """Read synthetic people under a resolved tenant context.

    The session is a synthetic stand-in for a future provider-issued identity;
    actor and tenant context are derived server-side, never from model output or
    client-supplied identity headers.
    """

    with engine.connect() as connection:
        try:
            with connection.begin():
                connection.execute(
                    text("SELECT set_app_context(:tenant_id, :actor_id, :proof)"),
                    {"tenant_id": context.tenant_id, "actor_id": context.actor_id, "proof": context_proof(context.tenant_id, context.actor_id)},
                )
                rows = connection.execute(text("SELECT id, tenant_id, node_id, name FROM people ORDER BY id")).mappings().all()
        finally:
            with connection.begin():
                connection.execute(text("SELECT clear_app_context()"))
    if not rows:
        raise HTTPException(status_code=404, detail="Not found")
    return [dict(row) for row in rows]


@app.get("/spike/people/{person_id}")
def person(person_id: str, context: AuthContext = Depends(fastapi_context(identity_store))) -> Dict[str, str]:
    """Return one person or a non-enumerating not-found response."""

    with engine.connect() as connection:
        try:
            with connection.begin():
                connection.execute(
                    text("SELECT set_app_context(:tenant_id, :actor_id, :proof)"),
                    {"tenant_id": context.tenant_id, "actor_id": context.actor_id, "proof": context_proof(context.tenant_id, context.actor_id)},
                )
                row = connection.execute(
                    text("SELECT id, tenant_id, node_id, name FROM people WHERE id = :person_id"),
                    {"person_id": person_id},
                ).mappings().first()
        finally:
            with connection.begin():
                connection.execute(text("SELECT clear_app_context()"))
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    return dict(row)
