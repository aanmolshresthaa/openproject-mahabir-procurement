# Compose v3.01 QA image

Build this Dockerfile from the root of the repository so Docker can copy
`distribution/procurement/plugin-source`. Use the matching API from
`distribution/procurement/procurement-service` and the [Compose overlay](../compose/README.md).
The existing release workflow and published v0.0.1 gem are separate from this QA build.
