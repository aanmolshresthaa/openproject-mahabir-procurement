# Working agreement

- Production redevelopment belongs in `production/`. Root-level `plugins/`,
  `procurement-service/`, and the root Compose setup are the preserved prototype.
- Keep feature branches under `codex/`. Read `CONTRIBUTING.md` before changes.
- Make small changes with acceptance criteria, reviewable diffs, and appropriate
  validation. Report limitations; packaging checks are not host integration tests.
- Never commit `.env`, passwords, credentials, database dumps, or Docker settings.
- Custom procurement state belongs in separate storage. No migrations, persistence
  models, native notification records, or queued jobs in OpenProject's database.
  A plugin's process still has OpenProject's database capabilities; do not claim
  that this convention establishes database-enforced isolation.
- Server-side authentication and resource authorization must precede protected
  operations. Browser-supplied user IDs are not authenticated identity.
- Do not install prototype and production variants together: they share a gem
  name and namespace. Use a separate host environment for integration testing.
- Do not start/upgrade a client's installation or delete volumes as part of checks.
