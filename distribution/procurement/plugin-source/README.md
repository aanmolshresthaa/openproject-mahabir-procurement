# Mahabir procurement plugin for OpenProject 18.0.2

Version 0.0.1 of the procurement Rails engine and Angular frontend, packaged from the locally verified OpenProject 18.0.2 build.

Includes a Procurement work-package tab, cross-project inbox, draft items and assignments, review/approval integration, attachments, revisions and timeline UI. Workflow data and attachment files are handled by the separate procurement API service, not this gem. OpenProject supplies authentication and project/work-package visibility.

Requires exactly OpenProject 18.0.2. Install into a custom OpenProject image and rebuild its frontend assets. Installing the gem into an already running container does not compile its UI and is not a persistent deployment.

The companion handoff archive includes installation notes and the matching API source. Configure the same MAHABIR_PROCUREMENT_CONTEXT_KEY and MAHABIR_OPENPROJECT_INSTANCE in both services, and set MAHABIR_PROCUREMENT_INTERNAL_ORIGIN on the OpenProject services. Keep the API and its PostgreSQL service on private container networks.

Verified locally: full frontend compilation, database upgrade, login, procurement context/inbox/listing/assignment APIs, draft creation and readback, and browser rendering with restored client data. Full approval, attachment and email-delivery regression testing remains outstanding. A screen-reader tab announcement has a missing translation key; the visible tab label works.

This package uses the official OpenProject Enterprise-token implementation and includes no replacement for it. No client database, account credentials or deployment secrets are included.

License: GPL-3.0-only; see LICENSE.md.
