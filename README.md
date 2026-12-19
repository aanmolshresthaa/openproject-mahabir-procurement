# Mahavir Shree International procurement demo

This repository runs a pinned OpenProject demo and an isolated procurement
database. Procurement code must never write to OpenProject's database.

## Version

The demo targets OpenProject `17.0.2`, released on 27 January 2026. This is a
reproducible approximation of an installation created about eight months before
September 2026, while including the January security fixes.

## Prerequisites

- Docker Desktop, OrbStack, Colima, or another Docker-compatible runtime
- Docker Compose v2
- At least 4 GB of memory available to containers

## Start

1. Copy `.env.example` to `.env`.
2. Replace `OPENPROJECT_SECRET_KEY_BASE` with a random value of at least 64 characters.
3. Run `docker compose up --build`.
4. Open <http://localhost:8080>.

The OpenProject database and procurement database use distinct containers,
credentials, users, databases, and volumes. OpenProject is not given the
procurement database password. The procurement service will only receive a
read-only OpenProject API credential when that integration is added.

OpenProject is available at <http://localhost:8080>; the procurement service
is available at <http://localhost:8090>, and captured demo email is available in
Mailpit at <http://localhost:8025>. On a fresh demo, OpenProject's initial
credentials are `admin` / `admin` and it immediately requires a password change.

## Current state

The first vertical slice includes a work-package Procurement tab, isolated
request and line-item storage, reviewer and approver selection, role-checked
workflow transitions, revise/resubmit behavior, comments, totals, and an
append-only event timeline protected by a database trigger.

Workflow email uses Action Mailer's synchronous `deliver_now` path. The local
demo routes SMTP to Mailpit; production should point the OpenProject SMTP
settings at the company's low-latency mail server. This path does not enqueue
GoodJob records in the OpenProject database.

## Upgrading a demo created before the Mahavir Shree International rename

The plugin, its routes and its internal identifiers were renamed from
`mahabir` to `mahavir` (for example `/mahavir_procurement/inbox` and the
`openproject-mahavir-procurement` gem). Rebuild the OpenProject image with
`docker compose up --build`.

OpenProject stores two of these identifiers in its own database: the project
module name and the role permission. On a demo database created before the
rename, run this once as an administrator so projects keep the module enabled
and roles keep the permission:

```sql
UPDATE enabled_modules SET name = 'mahavir_procurement' WHERE name = 'mahabir_procurement';
UPDATE role_permissions SET permission = 'view_mahavir_procurement' WHERE permission = 'view_mahabir_procurement';
```

Procurement data in `procurement-db` is unaffected. Update `PROCUREMENT_EMAIL_TO`
in your `.env` if it still points at the old mailbox.
