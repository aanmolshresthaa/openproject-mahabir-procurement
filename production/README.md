# Production foundation

An empty hybrid OpenProject plugin: a Ruby gem/Rails engine plus an Angular
module. No procurement screens, routes, API integration, persistence, permission
registrations, jobs, or emails are implemented here yet.

```text
production/
  Gemfile.plugins                    # Sample host integration
  plugins/openproject-mahabir-procurement/
    lib/open_project/                 # Ruby entry point and Rails engine
    frontend/module/main.ts           # Empty Angular module
    package.json                      # Frontend discovery metadata
    openproject-mahabir-procurement.gemspec
  script/check.rb                    # Local and CI packaging checks
```

The prototype remains at the repository root. The root Docker build still loads
that prototype; it does not load this new scaffold. Choose one variant per host.

Run `ruby production/script/check.rb` from the repository root. See
[`CONTRIBUTING.md`](../CONTRIBUTING.md) for the review workflow and
[`docs/architecture.md`](../docs/architecture.md) for the architecture proposal.

The provisional development target is the existing demo's OpenProject 17.0.2.
Host boot and Angular compilation have not been validated for this scaffold.
Confirm Mahabir's exact version and build a separate integration environment
before implementing the first task tab or claiming runtime compatibility.

Next reviewable change: connect this empty plugin to an isolated development
OpenProject, verify Ruby and Angular loading, and record reproducible checks.
