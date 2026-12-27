# ClariAsk development standards

## Git workflow

- Wait for Shankar’s explicit approval before making any further commits on `feat/initial-setup`.
- Fetch origin and start each new feature branch from the latest `origin/development`.
- Never commit or push directly to `development` or `production`.
- Open feature pull requests against `development` for testing. Promote reviewed changes from `development` to `production` through a separate pull request.

## Codex Cloud

Keep [ClariAsk-Frontend](https://github.com/shankarm02/ClariAsk-Frontend) and [ClariAsk-Backend](https://github.com/shankarm02/ClariAsk-Backend) as separate Git repositories. For work spanning both, verify access to both repositories and the intended branch in each before editing. Review and submit changes separately.

Cloud setup is pending verification. Cloud tasks cannot rely on uncommitted files, services running on the developer’s Mac, or its local virtual environment. Install dependencies from the checked-out branch. Use isolated test data and keep development and production credentials separate. Never commit secrets.

## Application boundaries

- Use Better Auth for identity and session management. FastAPI must verify the session and enforce organization membership and permissions for tenant-owned data.
- Use async Python for FastAPI routes, dependencies, services and worker I/O. Use SQLAlchemy AsyncSession with an async engine and psycopg 3. Keep blocking calls off the event loop.
- Use AG Grid React for tabular displays of database records. Fetch records through authorized API endpoints. Enforce tenant scope on the server even when the grid filters rows locally.

## Backend checks

Create a Python virtual environment and install `requirements.txt`. Check migrations with `alembic upgrade head --sql`. For login changes, run `python -m unittest -v test_login` against both running services with a disposable test account. Report skipped tests separately from passes.

## Phase 1 · Platform administration

- Keep the global Super Admin grant in `core.platform_admin` separate from tenant membership. Only the one-time management command may bootstrap the first administrator. Never grant platform privileges through registration, invitations, email domains, client state or workspace roles.
- Validate the Better Auth session and active platform grant in FastAPI on every admin operation. Return 401 for missing sessions and 403 for unauthorized identities. Validate the origin of browser mutations and avoid caching account data.
- Scope customer access to active organizations and current membership. An administrative grant alone never provides access to mailboxes, message bodies, OAuth tokens or customer conversations.
- Use async database transactions for changes, lock conflicting lifecycle operations and record audit events before commit. Never log passwords, session cookies, raw invitation tokens or private email contents.
- Create tenants pending activation. Capture organization details, owner and limits, then review. Require a matching authenticated identity and a valid single-use invitation to activate ownership. Store only the token digest. Expire invitations after 72 hours and revoke previous links on replacement.
- Confirm suspension, activation, invitation replacement and archival. Treat archived tenants as read-only. Test duplicate slugs, unauthorized access, wrong recipients, replay, suspension, reactivation and archival.
- Use live metrics and honest empty states. Use AG Grid Community for record lists, accessible controls, clear validation and responsive layouts. Keep unsupported modules out of navigation.
- Work locally with Docker PostgreSQL 18 on 127.0.0.1:5432 (clariask_local). Keep database migrations, testing and app traffic local. Do not start Railway tunnels or deploy to hosted environments unless explicitly requested. Run destructive or fixture-based tests only on a disposable database. Never apply local test migrations to production.
- Apply Alembic migrations first, then run Better Auth migrations with search path auth,core. Better Auth manages identities and sessions. Alembic owns platform roles, organizations, memberships, onboarding records and audit history.
- Require MFA and verify production authorization, transport, database roles and tenant isolation before a production release. Manual development invitation links are not an email delivery service.

## Phase 2 · Tenant workspaces

- Keep a single Better Auth login. Send platform admins to the administration portal. For tenant identities, select the only active membership or show the workspace chooser. Distinguish pending membership from suspended or archived access.
- Treat workspace IDs in links as selection hints. For every tenant API request, authenticate the user and check active membership and permissions in FastAPI. Use the restricted PostgreSQL role and transaction-local workspace and actor settings for tenant queries. Add a scoped RLS policy and explicit grants when adding tenant-owned tables.
- Serialize roster and seat changes with the workspace profile lock. Count unexpired invitations toward seat limits. A team invitation cannot grant ownership or create a platform administrator.
- Owners manage admin roles and can explicitly transfer ownership to a current teammate. Admins can invite or remove ordinary members only. Members can edit their own settings. Personal preferences are private to the member and workspace. Display names belong to the shared identity.
- Test crossed workspace IDs, role revocation, RLS cleanup after transactions, invitation conflicts, ownership transfer and suspended access on isolated PostgreSQL. Do not use customer identities for browser tests.
- Keep SMTP credentials on the server. Provide recovery and verification only when configured. Never include a token in application logs or analytics. Mailbox synchronization and briefing delivery are separate features.
