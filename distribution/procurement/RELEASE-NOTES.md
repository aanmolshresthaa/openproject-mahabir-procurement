# Procurement plugin 0.0.1 for OpenProject 18.0.2

This release pairs the Rails/Angular gem with the procurement API image at `ghcr.io/aanmolshresthaa/openproject-mahabir-procurement-api:0.0.1`.

The gem targets OpenProject 18.0.2 exactly. The OpenProject image must rebuild its frontend. The API uses its dedicated PostgreSQL database and persistent attachment storage. See INSTALL.md in the source distribution for environment settings and migrations.

The source build passed frontend compilation, restored database migration on PostgreSQL 17, login, procurement listing/context/inbox APIs, draft creation/readback and browser rendering. Test the deployment on PostgreSQL 18 and run full workflow, attachments and email regression before production.
