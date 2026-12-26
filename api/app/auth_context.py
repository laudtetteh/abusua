"""Synthetic authenticated context for the architecture spike.

The real identity provider is still deferred. These headers stand in for an
already-authenticated principal; the API validates their relationship before
touching the database, and PostgreSQL applies the second authorization layer.
"""

from dataclasses import dataclass

@dataclass(frozen=True)
class AuthContext:
    actor_id: str
    tenant_id: str


def resolve_context(x_actor_id: str, x_tenant_id: str) -> AuthContext:
    expected_tenants = {
        "a_m_admin": "t_methodist",
        "a_p_branch_a": "t_pentecostal",
        "a_p_branch_b": "t_pentecostal",
        "a_c_admin": "t_association",
    }
    if expected_tenants.get(x_actor_id) != x_tenant_id:
        raise ValueError("Actor is not authorized for tenant context")
    return AuthContext(actor_id=x_actor_id, tenant_id=x_tenant_id)


def fastapi_context():
    from fastapi import Header, HTTPException

    def dependency(
        x_actor_id: str = Header(..., alias="X-Actor-Id"),
        x_tenant_id: str = Header(..., alias="X-Tenant-Id"),
    ) -> AuthContext:
        try:
            return resolve_context(x_actor_id, x_tenant_id)
        except ValueError as error:
            raise HTTPException(status_code=403, detail=str(error))

    return dependency
