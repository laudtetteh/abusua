"""FastAPI boundary for synthetic tenant reads."""

import os
from typing import Dict, List

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import create_engine, text

from app.auth_context import AuthContext, fastapi_context


DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql+psycopg://app_user:app-spike-only@localhost:55432/community_ops_spike")
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
app = FastAPI(title="Community Ops Platform Spike", version="0.1.0")


@app.get("/health")
def health() -> Dict[str, str]:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/spike/people")
def people(context: AuthContext = Depends(fastapi_context())) -> List[Dict[str, str]]:
    """Read synthetic people under a resolved tenant context.

    The header is only a test stand-in. Production code must derive this value
    from authenticated identity and policy, never from model output.
    """

    with engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant_id, true), set_config('app.actor_id', :actor_id, true)"),
            {"tenant_id": context.tenant_id, "actor_id": context.actor_id},
        )
        rows = connection.execute(text("SELECT id, tenant_id, node_id, name FROM people ORDER BY id")).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="No records in authorized tenant scope")
    return [dict(row) for row in rows]
