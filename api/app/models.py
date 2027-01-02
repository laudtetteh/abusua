"""SQLAlchemy identity/session metadata for the first migration contract."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    PrimaryKeyConstraint,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base metadata shared by application models and Alembic."""


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    subject: Mapped[str] = mapped_column(String, unique=True, nullable=False)


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    node_label: Mapped[str] = mapped_column(String, nullable=False)


class OrganizationNode(Base):
    __tablename__ = "organization_nodes"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    parent_id: Mapped[str | None] = mapped_column(String)

    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="organization_nodes_id_tenant_key"),
        ForeignKeyConstraint(
            ["parent_id", "tenant_id"],
            ["organization_nodes.id", "organization_nodes.tenant_id"],
            name="organization_nodes_parent_tenant_fkey",
        ),
    )


class Person(Base):
    __tablename__ = "people"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    node_id: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["node_id", "tenant_id"],
            ["organization_nodes.id", "organization_nodes.tenant_id"],
            name="people_node_tenant_fkey",
        ),
    )


class Actor(Base):
    __tablename__ = "actors"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    role: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (
        UniqueConstraint("id", "tenant_id"),
        UniqueConstraint("id", "user_id"),
    )


membership_nodes = Table(
    "membership_nodes",
    Base.metadata,
    Column("actor_id", String, primary_key=True),
    Column("tenant_id", String, primary_key=True),
    Column("node_id", String, primary_key=True),
    ForeignKeyConstraint(["actor_id", "tenant_id"], ["memberships.actor_id", "memberships.tenant_id"]),
    ForeignKeyConstraint(
        ["node_id", "tenant_id"],
        ["organization_nodes.id", "organization_nodes.tenant_id"],
        name="membership_nodes_node_tenant_fkey",
    ),
)


actor_nodes = Table(
    "actor_nodes",
    Base.metadata,
    Column("actor_id", String, ForeignKey("actors.id"), nullable=False),
    Column("tenant_id", String, ForeignKey("tenants.id"), nullable=False),
    Column("node_id", String, nullable=False),
    PrimaryKeyConstraint("actor_id", "tenant_id", "node_id"),
    ForeignKeyConstraint(
        ["actor_id", "tenant_id"],
        ["actors.id", "actors.tenant_id"],
        name="actor_nodes_actor_tenant_fkey",
    ),
    ForeignKeyConstraint(
        ["node_id", "tenant_id"],
        ["organization_nodes.id", "organization_nodes.tenant_id"],
        name="actor_nodes_node_tenant_fkey",
    ),
)


class Membership(Base):
    __tablename__ = "memberships"

    actor_id: Mapped[str] = mapped_column(ForeignKey("actors.id"), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id"), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        ForeignKeyConstraint(["actor_id", "tenant_id"], ["actors.id", "actors.tenant_id"]),
    )


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    actor_id: Mapped[str] = mapped_column(ForeignKey("actors.id"), nullable=False)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        ForeignKeyConstraint(["actor_id", "tenant_id"], ["actors.id", "actors.tenant_id"]),
        ForeignKeyConstraint(["actor_id", "user_id"], ["actors.id", "actors.user_id"]),
    )
