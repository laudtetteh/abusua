"""FastAPI boundary for synthetic tenant reads."""

import os
from typing import Dict, List

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text

from app.auth_context import AuthContext, AuthError, fastapi_context, synthetic_identity_store


DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql+psycopg://app_user:app-spike-only@localhost:55432/community_ops_spike")
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
app = FastAPI(title="Community Ops Platform Spike", version="0.1.0")
identity_store = synthetic_identity_store()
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

    with engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant_id, true), set_config('app.actor_id', :actor_id, true)"),
            {"tenant_id": context.tenant_id, "actor_id": context.actor_id},
        )
        rows = connection.execute(text("SELECT id, tenant_id, node_id, name FROM people ORDER BY id")).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="Not found")
    return [dict(row) for row in rows]


@app.get("/spike/people/{person_id}")
def person(person_id: str, context: AuthContext = Depends(fastapi_context(identity_store))) -> Dict[str, str]:
    """Return one person or a non-enumerating not-found response."""

    with engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant_id, true), set_config('app.actor_id', :actor_id, true)"),
            {"tenant_id": context.tenant_id, "actor_id": context.actor_id},
        )
        row = connection.execute(
            text("SELECT id, tenant_id, node_id, name FROM people WHERE id = :person_id"),
            {"person_id": person_id},
        ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    return dict(row)
