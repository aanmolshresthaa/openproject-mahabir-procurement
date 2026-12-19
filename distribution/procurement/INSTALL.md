# OpenProject 18.0.2 procurement handoff

Send this entire archive to the deployment developer. The gem alone contains the OpenProject adapter and UI; the matching API source is required for the workflow to function.

## Install the plugin

The included Dockerfile and Gemfile.plugins unpack the gem into a path dependency and compile the OpenProject frontend. Build from this directory with:

```sh
docker build -t your-registry/openproject-procurement:18.0.2 .
```

Use that same custom image for OpenProject web, worker, cron, seeder/migration and procurement-delivery services. Preserve the target deployment's existing host name, HTTPS/proxy configuration, secrets, database URL and asset volume. This package does not contain their environment file. Do not copy the local demonstration login/password settings into their server.

The Dockerfile follows the verified version 18 source build, replacing the source-directory copy with gem extraction. This exact gem-based Dockerfile has not been rebuilt because Docker was unavailable at packaging time. Rebuild and stage it before deployment.

## Required companion services

Build the API from procurement-service/Dockerfile. It listens on port 8090 inside its container. Keep the API on a private network accessible to OpenProject and its own database; do not publish it as a public endpoint.

Provide a dedicated PostgreSQL database and persistent attachment volume. This snapshot's migration runner explicitly requires database `procurement_dev` and migration role `procurement_migrator`; do not silently rename these or remove the guard. Review and adapt the guard before choosing different production names. bootstrap-procurement.sql is the matching role-initialization script for a fresh procurement database. It consumes PROC_APP_PASSWORD and PROC_MIGRATOR_PASSWORD from the PostgreSQL container environment and creates restricted app/migration roles. Database creation/administration remains the deployer's responsibility.

Run `alembic upgrade head` using DATABASE_URL for the procurement_migrator role before API startup. Run the API with DATABASE_URL for procurement_app. Use the matching requirements/constraints files and service source supplied here. Do not run the integration test suite against live procurement data.

Set these environment variables:

| Variable | Where | Value |
|---|---|---|
| MAHABIR_PROCUREMENT_CONTEXT_KEY | OpenProject and API | Same newly generated 64-character lowercase hexadecimal secret |
| MAHABIR_OPENPROJECT_INSTANCE | OpenProject and API | Same stable identifier for their deployment |
| MAHABIR_PROCUREMENT_INTERNAL_ORIGIN | OpenProject | Internal API origin, e.g. http://procurement:8090 |
| DATABASE_URL | API/migrator | Separate role-specific procurement database URLs |
| MAHABIR_ATTACHMENT_ROOT | API | Persistent attachment mount, e.g. /var/lib/mahabir-attachments |
| MAHABIR_PROCUREMENT_MAILBOX | OpenProject delivery | Their intended procurement mailbox |

Configure the host's normal SMTP settings separately. Start a dedicated delivery process from the custom OpenProject image using:

```sh
bundle exec rails runner 'require "open_project/mahabir_procurement/delivery_worker"; OpenProject::MahabirProcurement::DeliveryWorker.new.run'
```

Do not set demonstration Gmail credentials or MAHABIR_DEVELOPMENT_INSTANCE for their deployment. Back up OpenProject data/assets and procurement data/attachments together before migrations. The OpenProject backup alone does not include procurement records.

## Validation and limits

The source build passed OpenProject 18.0.2 frontend compilation, migration of restored client data, login, context/inbox/list/assignment access, isolated draft creation/readback and browser rendering of the Procurement tab/form. The existing approved request remained visible. A full approval/attachment/email regression run remains necessary on staging. The screen-reader tab announcement currently has a missing translation key.

This package targets exactly OpenProject 18.0.2, not every 18.x release. Its gem version remains 0.0.1, matching the verified local plugin. Use SHA256SUMS to identify this particular handoff. No secrets, client SQL, attachment data, local credentials or Enterprise-token replacement are included.
