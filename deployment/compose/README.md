# Procurement Compose override for MSI

## 3.0x.1 for OpenProject 18

The web build includes the plugin source from the same Git revision as the
published Python API. The migration and API services both pull that image.
The override pins both sources and uses the existing procurement database.
The old gem version and checksum variables are unused.

For an existing compose-v2 deployment, replace the override URL in the
deployment command below and keep the existing secrets, project name and
base Compose file. Build the web image during deployment. The procurement
API is published for linux/amd64 and linux/arm64.

Use the existing Dokploy OpenProject Compose file first, and this override second. The override is designed for the known MSI service names (`db`, `cache`, `seeder`, `web`, `worker`, `cron`, `hocuspocus`) and `backend` network. It keeps the current main `db` definition and existing volumes, hostname, proxy labels and application environment. `procurement-delivery` extends the existing `worker` service from `PROCUREMENT_BASE_COMPOSE_FILE` to inherit its host settings and asset volume.

1. Confirm the current Compose filename, service names, project name and Docker Compose version. The override uses Compose `!override` (v2.24.4 or later) and inline config `content` (v2.23.1 or later). Remote Git Compose file support must also be available; otherwise download the override once and pass its local path using `-f`.
2. Append the entries from `procurement.env.example` to the existing Dokploy application environment. Set `PROCUREMENT_BASE_COMPOSE_FILE` to the absolute path of the actual base Compose file on the Dokploy server. The remote override needs this absolute path to inherit the worker configuration from the local file. Generate four independent random hexadecimal secrets (`openssl rand -hex 32` for each), fill the mailbox, and retain those values on subsequent updates.
3. Validate the combined model before applying it. Run from the existing Compose project directory using the same project name. Example for a base file named `compose.yaml`:

```sh
PROCUREMENT_BASE_COMPOSE_FILE="$PWD/compose.yaml" docker compose -f compose.yaml -f 'https://github.com/aanmolshresthaa/openproject-mahabir-procurement.git#compose-3.0x.1:deployment/compose/compose.procurement.yaml' config --quiet
```

This branch requires exactly OpenProject 18.0.2. Confirm the existing server version before migration. Preserve the current main PostgreSQL 18 database image and volume mount. The separate procurement database uses PostgreSQL 17. Test the full deployment and notifications on a staging copy first; email delivery is still to be verified.

4. Use the existing Dokploy Compose deployment command and insert the second `-f` argument immediately after its existing base file argument. Keep its `-p`, actual file path, and existing `up` flags. For example, if the command already uses `-p msi -f compose.yaml`:

```sh
compose -p msi -f compose.yaml -f 'https://github.com/aanmolshresthaa/openproject-mahabir-procurement.git#compose-3.0x.1:deployment/compose/compose.procurement.yaml' up -d --build
```

Dokploy prepends `docker` to the custom command. For a Compose version without remote Git file support, download this exact file into a persistent location on the server and use its file path in the second `-f` argument. Do not replace their existing project name, main database configuration or data volumes.

For rollback, use the earlier tagged Compose file and matching release settings.

## SMTP

Configure outbound SMTP in OpenProject Administration → Emails and notifications (or retain the existing working setting). The delivery worker loads the same OpenProject mailer settings when it starts. If SMTP settings change, restart the procurement-delivery service. `PROCUREMENT_MAILBOX` is the destination for approved requests, not the SMTP login.
