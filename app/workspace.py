"""Workspace operations run under a transaction-local, non-owner PostgreSQL role."""

from dataclasses import dataclass
from datetime import time
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import DB, User, audit, invite, rows

router = APIRouter(prefix="/workspaces/{oid}")


@dataclass(frozen=True)
class Workspace:
    db: AsyncSession
    oid: str
    actor: str
    role: str

    async def record(self, action: str):
        await audit(self.db, self.actor, self.oid, action)


async def current_workspace(
    oid: str, request: Request, user: User, db: DB
) -> Workspace:
    params = {"oid": oid, "actor": user.id}
    # Serialize membership changes, invitations and seat usage with platform changes.
    lock = "FOR SHARE" if request.method == "GET" else "FOR UPDATE"
    active = await db.scalar(
        text(
            """SELECT 1 FROM core.organization_profile
        WHERE organization_id=:oid AND status='active' """
            + lock
        ),
        params,
    )
    role = await db.scalar(
        text("""SELECT role FROM core.member
        WHERE "organizationId"=:oid AND "userId"=:actor"""),
        params,
    )
    if not active or role not in ("owner", "admin", "member"):
        raise HTTPException(403, "Workspace access unavailable.")
    await db.execute(text("SET LOCAL ROLE clariask_tenant"))
    await db.execute(
        text("""SELECT set_config('app.workspace',:oid,true),
         set_config('app.actor',:actor,true)"""),
        params,
    )
    return Workspace(db, oid, user.id, role)


Context = Annotated[Workspace, Depends(current_workspace)]


async def require_workspace_admin(ctx: Context):
    if ctx.role not in ("owner", "admin"):
        raise HTTPException(403, "Workspace administrator access required.")
    return ctx


Manager = Annotated[Workspace, Depends(require_workspace_admin)]


async def require_workspace_owner(ctx: Manager):
    if ctx.role != "owner":
        raise HTTPException(403, "Only the owner can assign roles.")
    return ctx


Owner = Annotated[Workspace, Depends(require_workspace_owner)]


@router.get("")
async def overview(ctx: Context):
    result = await rows(
        ctx.db,
        """
        SELECT o.id,o.name,o.slug,p.timezone,p.country_code,p.website,l.max_users,l.max_mailboxes,
          coalesce(s.preferences->>'follow_up_days','3')::int AS follow_up_days,
          (SELECT count(*) FROM core.member WHERE "organizationId"=o.id) AS members,
          (SELECT count(*) FROM core.invitation WHERE organization_id=o.id AND
            accepted_at IS NULL AND revoked_at IS NULL AND expires_at>now()) AS pending,
          coalesce(u.timezone,p.timezone) AS personal_timezone,
          coalesce(to_char(u.digest_time,'HH24:MI'),'09:00') AS digest_time,
          coalesce(u.digest_enabled,false) AS digest_enabled,
          u.user_id IS NOT NULL AS configured
        FROM core.organization o
        JOIN core.organization_profile p ON p.organization_id=o.id
        JOIN core.organization_limits l ON l.organization_id=o.id
        JOIN core.organization_settings s ON s.organization_id=o.id
        LEFT JOIN core.user_preferences u ON u.organization_id=o.id AND u.user_id=:actor
        WHERE o.id=:oid""",
        oid=ctx.oid,
        actor=ctx.actor,
    )
    if not result:
        raise HTTPException(404, "Workspace configuration missing.")
    return {**result[0], "role": ctx.role}


@router.get("/team")
async def team(ctx: Context):
    people = await rows(
        ctx.db,
        """SELECT id,name,email,role,self,joined_at FROM core.directory
        WHERE organization_id=:oid ORDER BY joined_at,id""",
        oid=ctx.oid,
    )
    pending = []
    if ctx.role in ("owner", "admin"):
        pending = await rows(
            ctx.db,
            """SELECT id,name,email,role,expires_at FROM core.invitation
            WHERE organization_id=:oid AND role<>'owner' AND accepted_at IS NULL
            AND revoked_at IS NULL AND expires_at>now() ORDER BY expires_at""",
            oid=ctx.oid,
        )
    return {"people": people, "pending": pending}


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class Invite(Input):
    name: str = Field(min_length=2, max_length=150)
    email: EmailStr
    role: Literal["member", "admin"] = "member"


@router.post("/invitations", status_code=201)
async def send_invite(ctx: Manager, data: Invite):
    if data.role == "admin" and ctx.role != "owner":
        raise HTTPException(403, "Only an owner can invite administrators.")
    p = {
        "oid": ctx.oid,
        "email": data.email.lower(),
        "uid": ctx.actor,
        "role": data.role,
        "owner": data.name,
        "phone": "",
        "designation": "",
    }
    await ctx.db.execute(
        text("""UPDATE core.invitation SET revoked_at=now() WHERE organization_id=:oid
        AND lower(email)=:email AND expires_at<=now() AND accepted_at IS NULL AND revoked_at IS NULL"""),
        p,
    )
    check = (
        await rows(
            ctx.db,
            """
        SELECT EXISTS(SELECT FROM core.directory WHERE organization_id=:oid AND lower(email)=:email)
           OR EXISTS(SELECT FROM core.invitation WHERE organization_id=:oid AND lower(email)=:email
               AND accepted_at IS NULL AND revoked_at IS NULL) AS duplicate,
           max_users <= (SELECT count(*) FROM core.member WHERE "organizationId"=:oid) +
               (SELECT count(*) FROM core.invitation WHERE organization_id=:oid AND accepted_at IS NULL
                AND revoked_at IS NULL AND expires_at>now()) AS full
        FROM core.organization_limits WHERE organization_id=:oid""",
            **p,
        )
    )[0]
    if check["duplicate"]:
        raise HTTPException(
            409, "This email already belongs to a member or pending invitation."
        )
    if check["full"]:
        raise HTTPException(
            409, "No seats available. Revoke an invitation or request more seats."
        )
    result = await invite(ctx.db, p)
    await ctx.record("team.invited." + data.role)
    return result


@router.post("/invitations/{invitation_id}/revoke")
async def revoke(invitation_id: UUID, ctx: Manager):
    result = await ctx.db.scalar(
        text("""UPDATE core.invitation SET revoked_at=now()
        WHERE organization_id=:oid AND id=:id AND revoked_at IS NULL AND accepted_at IS NULL
        AND role<>'owner' AND (role='member' OR :owner) RETURNING id"""),
        {"oid": ctx.oid, "id": invitation_id, "owner": ctx.role == "owner"},
    )
    if not result:
        raise HTTPException(404, "Invitation unavailable.")
    await ctx.record("team.invitation_revoked")
    return {"ok": True}


class Change(Input):
    role: Literal["member", "admin"]


@router.patch("/team/{member_id}")
async def change_role(member_id: str, ctx: Owner, data: Change):
    updated = await ctx.db.scalar(
        text("""UPDATE core.member SET role=:role WHERE id=:id
        AND "organizationId"=:oid AND role IN ('member','admin') AND "userId"<>:actor RETURNING id"""),
        {"oid": ctx.oid, "id": member_id, "role": data.role, "actor": ctx.actor},
    )
    if not updated:
        raise HTTPException(404, "Member unavailable.")
    await ctx.record("team.role_changed." + data.role)
    return {"ok": True}


@router.post("/team/{member_id}/remove")
async def remove(member_id: str, ctx: Manager):
    removed = await ctx.db.scalar(
        text("""DELETE FROM core.member WHERE id=:id AND "organizationId"=:oid
        AND "userId"<>:actor AND (role='member' OR (role='admin' AND :owner)) RETURNING id"""),
        {
            "oid": ctx.oid,
            "id": member_id,
            "actor": ctx.actor,
            "owner": ctx.role == "owner",
        },
    )
    if not removed:
        raise HTTPException(404, "Member unavailable.")
    await ctx.record("team.removed")
    return {"ok": True}


class Zone(Input):
    timezone: str = Field(max_length=100)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown time zone") from None
        return value


class Settings(Zone):
    name: str = Field(min_length=2, max_length=150)
    follow_up_days: int = Field(ge=1, le=90)


@router.patch("/settings")
async def settings(ctx: Manager, data: Settings):
    p = {**data.model_dump(), "oid": ctx.oid}
    await ctx.db.execute(
        text("UPDATE core.organization SET name=:name WHERE id=:oid"), p
    )
    await ctx.db.execute(
        text("""UPDATE core.organization_profile SET timezone=:timezone,
        updated_at=now() WHERE organization_id=:oid"""),
        p,
    )
    await ctx.db.execute(
        text("""UPDATE core.organization_settings SET preferences=preferences ||
        jsonb_build_object('follow_up_days',CAST(:follow_up_days AS integer)) WHERE organization_id=:oid"""),
        p,
    )
    await ctx.record("workspace.settings_updated")
    return {"ok": True}


class Preferences(Zone):
    digest_time: time
    digest_enabled: bool


@router.patch("/preferences")
async def preferences(ctx: Context, data: Preferences):
    await ctx.db.execute(
        text("""INSERT INTO core.user_preferences
        (organization_id,user_id,timezone,digest_time,digest_enabled)
        VALUES(:oid,:uid,:timezone,:digest_time,:digest_enabled)
        ON CONFLICT(organization_id,user_id) DO UPDATE SET timezone=excluded.timezone,
        digest_time=excluded.digest_time,digest_enabled=excluded.digest_enabled"""),
        {**data.model_dump(), "oid": ctx.oid, "uid": ctx.actor},
    )
    await ctx.record("preferences.updated")
    return {"ok": True}


class Transfer(Input):
    email: EmailStr


@router.post("/team/{member_id}/transfer")
async def transfer(member_id: str, data: Transfer, ctx: Owner):
    """Transfer to an existing teammate under the same lock as all roster changes."""
    params = {
        "id": member_id,
        "oid": ctx.oid,
        "actor": ctx.actor,
        "email": data.email.lower(),
    }
    target = await ctx.db.scalar(
        text("""SELECT id FROM core.directory
        WHERE organization_id=:oid AND id=:id AND NOT self
        AND role IN ('admin','member') AND lower(email)=:email"""),
        params,
    )
    if not target:
        raise HTTPException(409, "Confirm the teammate’s current email and workspace.")
    changed = await ctx.db.execute(
        text("""UPDATE core.member SET role=CASE WHEN id=:id THEN 'owner' ELSE 'admin' END
        WHERE "organizationId"=:oid AND (id=:id OR ("userId"=:actor AND role='owner'))"""),
        params,
    )
    if changed.rowcount != 2:
        raise HTTPException(409, "Ownership changed. Refresh the team list.")
    await ctx.record("team.ownership_transferred")
    return {"ok": True}
