"""Restrict workspace queries and allow concurrent team invitations."""

from alembic import op

revision = "b2000facade2"
down_revision = "a1000facade1"
branch_labels = depends_on = None

SCOPED = {
    "core.organization": "id",
    "core.organization_limits": "organization_id",
    "core.organization_profile": "organization_id",
    "core.organization_settings": "organization_id",
    "core.member": '"organizationId"',
    "core.invitation": "organization_id",
    "core.user_preferences": "organization_id",
    "audit.events": "organization_id",
}


def upgrade():
    op.execute("CREATE ROLE clariask_tenant NOLOGIN NOINHERIT NOBYPASSRLS")
    op.execute("GRANT clariask_tenant TO CURRENT_USER")
    op.execute("""ALTER TABLE core.invitation ADD COLUMN role text NOT NULL DEFAULT 'owner'
                CHECK(role IN ('owner','admin','member'))""")
    op.execute("DROP INDEX core.one_owner_invite")
    op.execute("""CREATE UNIQUE INDEX one_owner_invite ON core.invitation(organization_id)
        WHERE role='owner' AND accepted_at IS NULL AND revoked_at IS NULL""")
    op.execute("""CREATE UNIQUE INDEX pending_team_email ON core.invitation(organization_id,lower(email))
        WHERE accepted_at IS NULL AND revoked_at IS NULL""")
    op.execute("""CREATE TABLE core.user_preferences (
        organization_id text NOT NULL, user_id text NOT NULL, timezone text NOT NULL,
        digest_time time NOT NULL, digest_enabled boolean NOT NULL,
        PRIMARY KEY (organization_id,user_id),
        FOREIGN KEY (organization_id,user_id) REFERENCES core.member("organizationId","userId")
         ON DELETE CASCADE)""")
    for table, key in SCOPED.items():
        check = f"{key} = current_setting('app.workspace',true)"
        if table == "core.user_preferences":
            check += " AND user_id=current_setting('app.actor',true)"
        if table == "audit.events":
            check += " AND actor_id=current_setting('app.actor',true)"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY workspace_scope ON {table} TO clariask_tenant USING ({check}) WITH CHECK ({check})"
        )
    # Expose only the identities belonging to the verified workspace.
    op.execute("""CREATE VIEW core.directory WITH (security_barrier=true) AS
        SELECT m.id,m."organizationId" AS organization_id,m.role,m."createdAt" AS joined_at,
        u.name,u.email,m."userId"=current_setting('app.actor',true) AS self
        FROM core.member m JOIN auth."user" u ON m."userId"=u.id
        WHERE m."organizationId"=current_setting('app.workspace',true)""")
    op.execute("GRANT USAGE ON SCHEMA core,audit TO clariask_tenant")
    op.execute(
        "GRANT SELECT ON core.directory,core.organization,core.organization_limits,core.member,core.organization_settings TO clariask_tenant"
    )
    op.execute(
        "GRANT SELECT(timezone,country_code,organization_id,website) ON core.organization_profile TO clariask_tenant"
    )
    op.execute("GRANT UPDATE(name) ON core.organization TO clariask_tenant")
    op.execute(
        "GRANT UPDATE(timezone,updated_at) ON core.organization_profile TO clariask_tenant"
    )
    op.execute(
        "GRANT UPDATE(preferences) ON core.organization_settings TO clariask_tenant"
    )
    op.execute("GRANT SELECT,INSERT,UPDATE ON core.user_preferences TO clariask_tenant")
    op.execute("GRANT UPDATE(role),DELETE ON core.member TO clariask_tenant")
    op.execute(
        "GRANT SELECT(id,organization_id,email,name,role,expires_at,revoked_at,accepted_at),INSERT,UPDATE(revoked_at) ON core.invitation TO clariask_tenant"
    )
    op.execute("GRANT INSERT ON audit.events TO clariask_tenant")


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS(SELECT FROM core.invitation WHERE role<>'owner') OR EXISTS(SELECT FROM core.user_preferences)
        THEN RAISE EXCEPTION 'Archive Phase 2 records before downgrade'; END IF;
        END $$""")
    op.execute("DROP VIEW core.directory")
    for table in SCOPED:
        op.execute(f"DROP POLICY workspace_scope ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL PRIVILEGES ON {table} FROM clariask_tenant")
    op.execute("REVOKE USAGE ON SCHEMA core,audit FROM clariask_tenant")
    op.execute("DROP ROLE clariask_tenant")
    op.execute("DROP TABLE core.user_preferences")
    op.execute("DROP INDEX core.pending_team_email")
    op.execute("DROP INDEX core.one_owner_invite")
    op.execute("ALTER TABLE core.invitation DROP COLUMN role")
    op.execute("""CREATE UNIQUE INDEX one_owner_invite ON core.invitation(organization_id)
        WHERE accepted_at IS NULL AND revoked_at IS NULL""")
