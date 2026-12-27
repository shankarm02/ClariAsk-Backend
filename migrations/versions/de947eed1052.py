"""Bootstrap Better Auth identities, organizations and memberships.

Run before enabling the Organization plugin. Better Auth owns the shared
auth.user table and manages the remaining authentication tables separately.
Use auth,core as the Better Auth connection search path after upgrading.
Alembic owns core.organization and core.member.
"""

from alembic import op
import sqlalchemy as sa


revision = "de947eed1052"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.schema.CreateSchema("auth", if_not_exists=True))
    op.execute(sa.schema.CreateSchema("core", if_not_exists=True))
    # Refuse to split existing identities or memberships across namespaces.
    op.execute("""
        DO $$
        BEGIN
            IF to_regclass('public."user"') IS NOT NULL
               OR to_regclass('public.organization') IS NOT NULL
               OR to_regclass('public.member') IS NOT NULL THEN
                RAISE EXCEPTION 'Migrate existing public identity tables before applying de947eed1052';
            END IF;
        END $$;
    """)
    # Match Better Auth's default text IDs and case-sensitive column names.
    # Existing installations may already have users and linked sessions.
    op.create_table(
        "user",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("email", sa.Text, nullable=False, unique=True),
        sa.Column("emailVerified", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("image", sa.Text),
        sa.Column("createdAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updatedAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema="auth",
        if_not_exists=True,
    )
    op.create_table(
        "organization",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("slug", sa.Text, nullable=False, unique=True),
        sa.Column("logo", sa.Text),
        sa.Column("createdAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("metadata", sa.Text),
        schema="core",
    )
    op.create_table(
        "member",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("organizationId", sa.Text, sa.ForeignKey("core.organization.id", ondelete="CASCADE"), nullable=False),
        sa.Column("userId", sa.Text, sa.ForeignKey("auth.user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.Text, nullable=False, server_default="member"),
        sa.Column("createdAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organizationId", "userId", name="uq_member_organization_user"),
        schema="core",
    )
    # The unique constraint already indexes organization-first lookups.
    op.create_index("ix_member_user", "member", ["userId"], schema="core")


def downgrade() -> None:
    op.drop_table("member", schema="core")
    op.drop_table("organization", schema="core")
    # Leave shared schemas in place because other tables may use them.
    # Never drop shared identities, even when this migration bootstrapped them.
