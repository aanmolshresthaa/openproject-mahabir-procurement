# Publish the version 18 procurement build through GitHub

Repository: `aanmolshresthaa/openproject-mahabir-procurement` (private). The GitHub repository's previous main branch contains the older prototype. This package adds a separate distribution directory and release workflow.

1. Authenticate GitHub CLI with `gh auth login -h github.com` and verify `gh auth status`.
2. Clone the existing repository to a new local directory, then create a release branch.
3. Extract this archive into that clone. Stage `.github/workflows/procurement-release.yml`, `distribution/procurement/` and `RELEASE-SETUP.md`. Review, commit, and push the branch. If `v0.0.1` already exists, select a new gem version and rebuild instead of moving the tag.
4. Tag that reviewed commit `v0.0.1` and push the tag. GitHub Actions will verify the packaged gem checksum, build and push the API for amd64 and arm64, and create a release for the matching gem and checksum.
5. Inspect the Actions result and the actual release/assets and registry image before sharing the deployment configuration.

The client gets a fine-grained GitHub token with read access to repository contents for the inline build, and separate GHCR read access for the private API image. In their configuration set `OPENPROJECT_VERSION=18.0.2`, `PROCUREMENT_PLUGIN_VERSION=0.0.1`, and use the gem SHA-256 from the release. Merge the supplied inline build fragment and add the companion service definitions from the deployment configuration. Both `procurement` and `procurement-migrate` use `ghcr.io/aanmolshresthaa/openproject-mahabir-procurement-api:${PROCUREMENT_PLUGIN_VERSION}`. The procurement database and attachment volume are retained between releases.

The release workflow is prepared locally. It has not run on GitHub, and the gem and API have not been published by this kit yet.
