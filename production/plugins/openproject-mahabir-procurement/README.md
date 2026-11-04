# Mahabir procurement plugin

Version 0.0.1 is an empty scaffold containing a Rails engine and Angular module.
This is an OpenProject plugin and requires OpenProject core to run; it is not a
standalone Rails application. The provisional host target is 17.0.2, pending
confirmation of the client's installation and integration verification.

## Development integration

Use a separate OpenProject development host. Copy/mount this directory into
`/app/vendor/plugins/openproject-mahabir-procurement`, use the sample
`production/Gemfile.plugins` from the repository, install host dependencies, and
rebuild host frontend assets. Do not load the prototype with this gem: both use
the same name and namespace. The existing root demo is deliberately unchanged.

The module currently registers no UI. A successful boot should leave the host
unchanged; a later integration check must explicitly verify both engine and
frontend loading. For uninstall, remove the gem entry and rebuild the host.

## Contribution and status

Use the repository's `CONTRIBUTING.md` and pull-request template. Report bugs
through <https://github.com/Notblup/openproject-mahabir-procurement/issues>.
This foundation is not a production release.
Authors: Mahabir International contributors.

License: GNU GPL version 3 only; see `LICENSE.md`.
