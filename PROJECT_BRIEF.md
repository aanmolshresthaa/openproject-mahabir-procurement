# Mahavir Shree International Procurement Plugin — Agent Brief

## Purpose

Add procurement requests to OpenProject work packages without storing procurement records in, or writing procurement workflow data to, the OpenProject database. The plugin may read OpenProject users, projects, memberships, and work packages; procurement persistence lives in a separate PostgreSQL database.

## Architecture

- **OpenProject 17.0.2**: self-hosted demo and native UI integration.
- **Ruby plugin** (`plugins/openproject-mahavir-procurement`): registers OpenProject menus/work-package tab, supplies authenticated OpenProject context, proxies requests to the procurement service, and sends email synchronously.
- **FastAPI service** (`procurement-service`): owns procurement validation, workflow, UI pages, and API.
- **Separate PostgreSQL containers**: `openproject-db` and `procurement-db` have separate credentials and volumes.
- **Mailpit**: captures local demo SMTP at <http://localhost:8025>.

OpenProject never receives the procurement database password. Normal procurement actions do not create or update OpenProject records. Administrative demo setup (creating users/project memberships) is separate from plugin runtime behavior.

## Implemented Features

- Procurement tab inside each work package, with a red action-count badge.
- Create requests with description, quantity, unit, and estimated rate line items.
- Requester chooses reviewer and final approver from active project members.
- Role-checked workflow: `draft → in_review → reviewed → approved → sent_to_procurement`.
- Reviewer/approver can request revision or reject; requester can edit and resubmit.
- Comments plus an immutable event timeline with snapshots of changes.
- Global **Procurement** inbox showing items requiring the current user's action and items waiting on others.
- Project **Procurements** page showing all project requests, connected work packages, people, status, revision, totals, and filters.
- Synchronous workflow email via Action Mailer `deliver_now`; local messages go to Mailpit. No GoodJob mail record is enqueued.
- Email routing: submit → reviewer, revision/rejection → requester, review → approver, final send → fixed procurement email.

Attachments and purchasing/payment execution are **not yet implemented**.

## Data Model

The procurement database contains:

- `procurement_requests`: OpenProject reference IDs, role snapshots, status, revision, timestamps.
- `procurement_items`: line items and calculated totals.
- `procurement_events`: append-only audit history; database triggers reject updates/deletes.

OpenProject IDs are references only; no foreign-key connection crosses the databases.

## Main Entry Points

- Work-package tab: `/projects/:project/work_packages/:id/procurement`
- Global inbox: `/mahavir_procurement/inbox`
- Project register: `/projects/:project/procurements`
- Rails proxy: `/mahavir_procurement/api/*path`
- FastAPI implementation: `procurement-service/app/main.py`
- Shared UI styles and helpers: `procurement-service/app/styles.css`, `procurement-service/app/common.js` (served through the proxy as `/mahavir_procurement/api/styles-css` and `/mahavir_procurement/api/common-javascript`)
- OpenProject controller: `plugins/openproject-mahavir-procurement/app/controllers/mahavir_procurement_controller.rb`
- OpenProject frontend registration: `plugins/openproject-mahavir-procurement/frontend/module/main.ts`
- Database schema: `procurement-service/db/init.sql`

## Run and Verify

From the repository root:

```bash
docker compose up -d
docker compose ps
```

OpenProject is currently configured for <http://localhost:8080>. The procurement API and Mailpit ports are bound to `127.0.0.1`; only OpenProject is exposed on port `8080`.

For this Codex host, Docker may require the configured socket and CLI paths already used in this task. Do not run `docker compose down -v`: the `-v` flag deletes stored demo data.

## Demo State and Constraints

- Demo users include requester, reviewer, approver, procurement officer, HOD, and Dean; retrieve or reset credentials administratively rather than committing plaintext passwords.
- HOD and Dean are members of `demo-project` with the `Member` role.
- `.env` contains local secrets and currently sets `OPENPROJECT_HOST=localhost:8080`; do not publish it.
- Tailscale testing requires changing `OPENPROJECT_HOST` to the host's Tailscale IP plus `:8080`, then recreating only the OpenProject container so it receives the new environment value.
- Preserve `OPENPROJECT_SECRET_KEY_BASE`, both database volumes/dumps, and the OpenProject assets volume during migration.

## Recommended Next Work

1. Add procurement attachments with isolated storage and audit events.
2. Add an email delivery ledger/retry mechanism in the procurement database while retaining zero writes to OpenProject.
3. Add automated API/workflow tests and authorization regression tests.
4. Add backup/restore scripts for both PostgreSQL databases and OpenProject assets.
5. Prepare a production override with HTTPS, a real SMTP server, backups, and only port `443` exposed.
