"""Platform access, onboarding and administrative history."""

from alembic import op

revision = "a1000facade1"
down_revision = "de947eed1052"
branch_labels = depends_on = None


def upgrade():
    op.execute("CREATE SCHEMA IF NOT EXISTS audit")
    op.execute("""
    CREATE TABLE core.platform_admin (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id text UNIQUE NOT NULL REFERENCES auth."user",
        role text NOT NULL DEFAULT 'super_admin' CHECK (role='super_admin'),
        status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
        created_by text REFERENCES auth."user",
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    )""")
    op.execute("""
    CREATE TABLE core.organization_profile (
        organization_id text PRIMARY KEY REFERENCES core.organization,
        country_code text NOT NULL, timezone text NOT NULL,
        industry text, website text, company_size text, internal_notes text,
        status text NOT NULL DEFAULT 'pending'
            CHECK(status IN ('pending','active','suspended','archived')),
        created_by text NOT NULL REFERENCES auth."user",
        updated_at timestamptz NOT NULL DEFAULT now(),
        trial_ends_at date, suspended_at timestamptz, archived_at timestamptz
    )""")
    op.execute("""
    CREATE TABLE core.organization_limits (
        organization_id text PRIMARY KEY REFERENCES core.organization,
        max_users int NOT NULL CHECK(max_users>0),
        max_mailboxes int NOT NULL CHECK(max_mailboxes>=0)
    )""")
    op.execute("""
    CREATE TABLE core.organization_settings (
        organization_id text PRIMARY KEY REFERENCES core.organization,
        preferences jsonb NOT NULL DEFAULT '{}'::jsonb
    )""")
    op.execute("""
    CREATE TABLE core.invitation (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        organization_id text NOT NULL REFERENCES core.organization,
        email text NOT NULL, name text NOT NULL, phone text, designation text,
        token_digest text UNIQUE NOT NULL,
        created_by text NOT NULL REFERENCES auth."user",
        created_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL DEFAULT now()+interval '72 hours',
        accepted_at timestamptz, revoked_at timestamptz
    )""")
    op.execute("""CREATE UNIQUE INDEX one_owner_invite ON core.invitation(organization_id)
        WHERE accepted_at IS NULL AND revoked_at IS NULL""")
    op.execute("""
    CREATE TABLE audit.events (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        organization_id text REFERENCES core.organization,
        actor_id text NOT NULL REFERENCES auth."user",
        action text NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )""")
    op.execute("CREATE INDEX events_recent ON audit.events(created_at DESC)")
    op.execute("CREATE INDEX profile_status ON core.organization_profile(status)")


def downgrade():
    for table in (
        "audit.events",
        "core.invitation",
        "core.organization_settings",
        "core.organization_limits",
        "core.organization_profile",
        "core.platform_admin",
    ):
        op.execute(f"DROP TABLE {table}")
