import hashlib
import secrets
from datetime import date
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import SessionLocal
from app.identity import Identity, current_user

router = APIRouter()


async def transaction():
    async with SessionLocal.begin() as session:
        yield session


DB = Annotated[AsyncSession, Depends(transaction, scope="function")]
User = Annotated[Identity, Depends(current_user)]


async def is_admin(db, user):
    return bool(
        await db.scalar(
            text("""SELECT 1 FROM core.platform_admin
        WHERE user_id=:uid AND role='super_admin' AND status='active'"""),
            {"uid": user.id},
        )
    )


async def require_admin(user: User, db: DB):
    if not await is_admin(db, user):
        raise HTTPException(403, "Platform administrator access required")
    return user


Admin = Annotated[Identity, Depends(require_admin)]


@router.get("/me")
async def me(user: User, db: DB):
    memberships = await db.execute(
        text("""SELECT o.name,o.id,m.role,p.status FROM core.member m
        JOIN core.organization o ON m."organizationId"=o.id
        JOIN core.organization_profile p ON p.organization_id=o.id
        WHERE m."userId"=:uid ORDER BY o.name"""),
        {"uid": user.id},
    )
    access = memberships.mappings().all()
    return {
        **user.model_dump(),
        "admin": await is_admin(db, user),
        "workspaces": [w for w in access if w["status"] == "active"],
        "restricted": any(w["status"] in ("suspended", "archived") for w in access),
    }


class Details(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True, extra="forbid", str_max_length=250
    )
    name: str = Field(min_length=2, max_length=150)
    country_code: str = Field(pattern="^[A-Z]{2}$")
    timezone: str
    industry: str = ""
    website: str = ""
    company_size: str = ""
    internal_notes: str = Field(default="", max_length=2000)
    max_users: int = Field(ge=1, le=1000000)
    max_mailboxes: int = Field(ge=0, le=1000000)
    trial_ends_at: date | None = None

    @field_validator("timezone")
    @classmethod
    def validate_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Invalid timezone") from None
        return value

    @field_validator("website")
    @classmethod
    def validate_url(cls, value):
        if value:
            HttpUrl(value)
        return value


class Tenant(Details):
    slug: str = Field(pattern="^[a-z0-9]+(-[a-z0-9]+)*$", max_length=100)
    owner: str = Field(min_length=2)
    email: EmailStr
    phone: str = ""
    designation: str = ""


async def audit(db, uid, oid, action):
    await db.execute(
        text("""INSERT INTO audit.events(actor_id,organization_id,action)
        VALUES (:uid,:oid,:action)"""),
        {"uid": uid, "oid": oid, "action": action},
    )


async def rows(db, sql, **params):
    return (await db.execute(text(sql), params)).mappings().all()


@router.get("/admin/dashboard")
async def dashboard(user: Admin, db: DB):
    return (
        await rows(
            db,
            """
    SELECT count(*) AS total, count(*) FILTER(WHERE status='active') AS active,
      count(*) FILTER(WHERE status='pending') AS pending,
      count(*) FILTER(WHERE status='suspended') AS suspended,
      count(*) FILTER(WHERE status='archived') AS archived,
      (SELECT count(DISTINCT "userId") FROM core.member) AS users,
      (SELECT count(*) FROM core.invitation WHERE accepted_at IS NULL AND revoked_at IS NULL AND expires_at>now()) AS invitations,
      (SELECT json_agg(g ORDER BY g.month) FROM (
       SELECT to_char(d,'YYYY-MM-DD') AS month, count(o.id) AS added FROM
       generate_series(date_trunc('month',now() AT TIME ZONE 'UTC')-interval '5 months',date_trunc('month',now() AT TIME ZONE 'UTC'),interval '1 month') d
       LEFT JOIN core.organization o ON date_trunc('month',o."createdAt" AT TIME ZONE 'UTC')=d GROUP BY d
      ) g) AS growth FROM core.organization_profile
    """,
        )
    )[0]


TENANTS = """
SELECT o.id,o.name,o.slug,o."createdAt" AS created_at,p.*,l.max_users,l.max_mailboxes,
 coalesce(own.name,i.name) AS owner,coalesce(own.email,i.email) AS email,
 CASE WHEN own.email IS NULL OR own.email=i.email THEN coalesce(i.phone,'') ELSE '' END AS phone,
 CASE WHEN own.email IS NULL OR own.email=i.email THEN coalesce(i.designation,'') ELSE '' END AS designation,i.expires_at,
 (SELECT count(*) FROM core.member WHERE "organizationId"=o.id) AS users
 FROM core.organization o JOIN core.organization_profile p ON p.organization_id=o.id
 JOIN core.organization_limits l USING(organization_id)
 LEFT JOIN LATERAL (SELECT u.name,u.email FROM core.member m JOIN auth."user" u ON u.id=m."userId"
 WHERE m."organizationId"=o.id AND m.role='owner' ORDER BY m.id LIMIT 1) own ON true
 LEFT JOIN LATERAL (SELECT * FROM core.invitation WHERE organization_id=o.id AND role='owner' AND revoked_at IS NULL
 ORDER BY created_at DESC LIMIT 1) i ON true
"""


@router.get("/admin/tenants")
async def tenants(
    user: Admin,
    db: DB,
    q: str = Query("", max_length=120),
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
):
    return await rows(
        db,
        TENANTS
        + """ WHERE concat_ws(' ',o.name,o.slug,coalesce(own.email,i.email),p.status) ILIKE :q
        ORDER BY o."createdAt" DESC,o.id LIMIT :limit OFFSET :offset""",
        q=f"%{q}%",
        limit=limit,
        offset=offset,
    )


@router.get("/admin/tenants/{oid}")
async def tenant(oid: str, user: Admin, db: DB):
    data = await rows(db, TENANTS + " WHERE o.id=:oid", oid=oid)
    if not data:
        raise HTTPException(404, "Tenant not found")
    return data[0]


@router.get("/admin/{section}")
async def listing(
    section: Literal["users", "invitations", "audit-events"],
    user: Admin,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    tenant_id: str = "",
):
    sql = {
        "users": """SELECT u.name,u.email,m.role,o.name AS tenant,m."createdAt" AS created_at
        FROM core.member m JOIN auth."user" u ON m."userId"=u.id JOIN core.organization o ON o.id=m."organizationId"
        WHERE (:oid='' OR o.id=:oid) ORDER BY m."createdAt" DESC,m.id""",
        "invitations": """SELECT o.name AS tenant,o.id,i.email,i.name,i.expires_at,
        CASE WHEN i.revoked_at IS NOT NULL THEN 'revoked' WHEN i.accepted_at IS NOT NULL THEN 'accepted'
          WHEN i.expires_at<=now() THEN 'expired' ELSE 'pending' END AS status
        FROM core.invitation i JOIN core.organization o ON i.organization_id=o.id
        WHERE (:oid='' OR o.id=:oid) ORDER BY i.created_at DESC,i.id""",
        "audit-events": """SELECT e.action,e.created_at,u.email AS actor,o.name AS tenant
        FROM audit.events e JOIN auth."user" u ON e.actor_id=u.id LEFT JOIN core.organization o ON o.id=e.organization_id
        WHERE (:oid='' OR o.id=:oid) ORDER BY e.created_at DESC,e.id""",
    }[section]
    return await rows(
        db,
        sql + " LIMIT :limit OFFSET :offset",
        oid=tenant_id,
        limit=limit,
        offset=offset,
    )


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


async def invite(db, params):
    token = secrets.token_urlsafe(32)
    await db.execute(
        text("""INSERT INTO core.invitation
        (organization_id,email,name,phone,designation,created_by,token_digest,role)
        VALUES (:oid,lower(:email),:owner,:phone,:designation,:uid,:digest,:role)"""),
        {"role": "owner", **params, "digest": digest(token)},
    )
    return {"id": params["oid"], "token": token}


@router.post("/admin/tenants", status_code=201)
async def create(data: Tenant, user: Admin, db: DB):
    p = dict(**data.model_dump(), oid=str(uuid4()), uid=user.id)
    if not await db.scalar(
        text("""INSERT INTO core.organization(id,name,slug)
        VALUES (:oid,:name,:slug) ON CONFLICT(slug) DO NOTHING RETURNING id"""),
        p,
    ):
        raise HTTPException(409, "That workspace slug is already in use.")
    await db.execute(
        text("""INSERT INTO core.organization_profile
        (organization_id,country_code,timezone,industry,website,company_size,internal_notes,trial_ends_at,created_by)
        VALUES (:oid,:country_code,:timezone,:industry,:website,:company_size,:internal_notes,:trial_ends_at,:uid)"""),
        p,
    )
    await db.execute(
        text(
            "INSERT INTO core.organization_limits VALUES (:oid,:max_users,:max_mailboxes)"
        ),
        p,
    )
    await db.execute(
        text("INSERT INTO core.organization_settings(organization_id) VALUES (:oid)"), p
    )
    await audit(db, user.id, p["oid"], "tenant.created")
    return await invite(db, p)


async def lock(db, oid):
    status = await db.scalar(
        text(
            "SELECT status FROM core.organization_profile WHERE organization_id=:oid FOR UPDATE"
        ),
        {"oid": oid},
    )
    if not status:
        raise HTTPException(404, "Tenant not found")
    if status == "archived":
        raise HTTPException(409, "Archived tenants are read-only.")
    return status


@router.patch("/admin/tenants/{oid}")
async def edit(oid: str, data: Details, user: Admin, db: DB):
    await lock(db, oid)
    p = dict(**data.model_dump(), oid=oid)
    if data.max_users < await db.scalar(
        text("""SELECT (SELECT count(*) FROM core.member WHERE "organizationId"=:oid)
        + (SELECT count(*) FROM core.invitation WHERE organization_id=:oid AND accepted_at IS NULL
           AND revoked_at IS NULL AND expires_at>now())"""),
        p,
    ):
        raise HTTPException(
            409, "Limit cannot be lower than occupied and reserved seats."
        )
    await db.execute(text("UPDATE core.organization SET name=:name WHERE id=:oid"), p)
    await db.execute(
        text("""UPDATE core.organization_profile SET country_code=:country_code,timezone=:timezone,
        industry=:industry,website=:website,company_size=:company_size,internal_notes=:internal_notes,
        trial_ends_at=:trial_ends_at,updated_at=now() WHERE organization_id=:oid"""),
        p,
    )
    await db.execute(
        text("""UPDATE core.organization_limits SET max_users=:max_users,max_mailboxes=:max_mailboxes
        WHERE organization_id=:oid"""),
        p,
    )
    await audit(db, user.id, oid, "tenant.updated")
    return {"id": oid}


@router.post("/admin/tenants/{oid}/{action}")
async def change(
    oid: str,
    action: Literal["suspend", "activate", "archive", "reissue"],
    user: Admin,
    db: DB,
):
    status = await lock(db, oid)
    target = {"suspend": "suspended", "activate": "active", "archive": "archived"}
    if (
        action
        not in {
            "pending": ["archive", "reissue"],
            "active": ["suspend", "archive"],
            "suspended": ["activate", "archive"],
        }[status]
    ):
        raise HTTPException(409, "Refresh the tenant to see available actions.")
    p = {"oid": oid, "uid": user.id}
    await audit(db, user.id, oid, "tenant." + action)
    if status != "pending" and action == "archive":
        await db.execute(
            text("""UPDATE core.invitation SET revoked_at=now()
            WHERE organization_id=:oid AND accepted_at IS NULL AND revoked_at IS NULL"""),
            p,
        )
    if status == "pending":
        previous = (
            (
                await db.execute(
                    text("""UPDATE core.invitation SET revoked_at=now()
            WHERE organization_id=:oid AND revoked_at IS NULL AND accepted_at IS NULL
            RETURNING name AS owner,email,designation,phone"""),
                    p,
                )
            )
            .mappings()
            .one()
        )
        if action == "reissue":
            return await invite(db, {**p, **previous})
    await db.execute(
        text("""UPDATE core.organization_profile SET status=:status,updated_at=now(),
        suspended_at=CASE WHEN :status='suspended' THEN now() END,
        archived_at=CASE WHEN :status='archived' THEN now() END WHERE organization_id=:oid"""),
        dict(p, status=target[action]),
    )
    return {"id": oid}


class Token(BaseModel):
    token: str = Field(min_length=40, max_length=64)


async def lookup(db, token):
    data = await rows(
        db,
        """SELECT i.organization_id,i.email,i.name,i.role,o.name AS tenant FROM core.invitation i
        JOIN core.organization o ON o.id=i.organization_id
        JOIN core.organization_profile p ON p.organization_id=o.id
        WHERE i.token_digest=:digest AND i.expires_at>clock_timestamp() AND i.revoked_at IS NULL
        AND i.accepted_at IS NULL AND ((i.role='owner' AND p.status='pending') OR
        (i.role IN ('member','admin') AND p.status='active'))""",
        digest=digest(token),
    )
    if not data:
        raise HTTPException(410, "This invitation has expired or is no longer valid.")
    return data[0]


@router.post("/invitations/preview")
async def preview(data: Token, db: DB):
    return await lookup(db, data.token)


@router.post("/invitations/accept")
async def accept(data: Token, user: User, db: DB):
    info = await lookup(db, data.token)
    if info["email"] != user.email.lower():
        raise HTTPException(403, "Sign in with the invited email.")
    oid = info["organization_id"]
    await lock(db, oid)
    info = await lookup(db, data.token)
    if not await db.scalar(
        text("""SELECT max_users > (SELECT count(*) FROM core.member WHERE "organizationId"=:oid)
           FROM core.organization_limits WHERE organization_id=:oid"""),
        {"oid": oid},
    ):
        raise HTTPException(409, "Workspace has no available seats.")
    p = {"oid": oid, "uid": user.id, "id": str(uuid4()), "digest": digest(data.token)}
    await db.execute(
        text(
            """UPDATE core.invitation SET accepted_at=now() WHERE token_digest=:digest"""
        ),
        p,
    )
    added = await db.scalar(
        text(
            """INSERT INTO core.member(id,"organizationId","userId",role) VALUES (:id,:oid,:uid,:role) ON CONFLICT DO NOTHING RETURNING id"""
        ),
        {**p, "role": info["role"]},
    )
    if not added:
        raise HTTPException(409, "Already a member of this workspace.")
    if info["role"] == "owner":
        await db.execute(
            text("""UPDATE core.organization_profile SET status='active',updated_at=now()
          WHERE organization_id=:oid"""),
            p,
        )
    await audit(db, user.id, oid, "invitation.accepted")
    return {"id": oid}
