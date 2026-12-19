# Reusable OpenProject procurement Dockerfile

Use this tagged build recipe as the Compose build context. Build arguments select the official OpenProject base and the public procurement gem release.

```yaml
build:
  context: 'https://github.com/aanmolshresthaa/openproject-mahabir-procurement.git#build-v1:deployment/openproject'
  dockerfile: Dockerfile
  args:
    OPENPROJECT_VERSION: ${OPENPROJECT_VERSION:-18.0.2}
    PROCUREMENT_PLUGIN_VERSION: ${PROCUREMENT_PLUGIN_VERSION:-0.0.1}
    PROCUREMENT_PLUGIN_SHA256: ${PROCUREMENT_PLUGIN_SHA256:?Set the published gem checksum}
```

Use the matching public API image `ghcr.io/aanmolshresthaa/openproject-mahabir-procurement-api:${PROCUREMENT_PLUGIN_VERSION:-0.0.1}` for procurement and procurement-migrate. The other procurement service and environment definitions are still required.

The current release 0.0.1 requires OpenProject 18.0.2. Its SHA-256 is `b53a5a12e179100c558a87e27e6f3e59c5bf79f301e3bc560c363ee817ea2fb7`. Select compatible versions and match the published gem checksum for each subsequent release. The tag `build-v1` pins the build recipe independently of the gem version.
