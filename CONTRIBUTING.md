# Development and review

## Repository layout

`prototype-baseline` preserves the initial demo source, not its databases/files.
`production/` is the clean implementation. Keep prototype changes separate from
production work. `docs/architecture.md` is a proposal, not an approved specification.

## Branches and commits

- `main`: baseline plus changes merged after review.
- `codex/production-foundation`: the first production scaffold for review.
- Subsequent work: `codex/<short-feature-name>`, branched from updated `main`.
- One business outcome per pull request; use descriptive commits, e.g.
  `feat: show procurement tab` or `fix: check access before reading a request`.

Before a feature, state its acceptance criteria in an issue or pull-request body.
Implement and check it, inspect the diff, then open a pull request against `main`.
The author responds to review findings; another person approves before merge.
AI-assisted review can supplement that review, but authors should not describe
their own checks as independent approval.

## Current checks

From the repository root:

```bash
ruby production/script/check.rb
git diff --check
```

The script checks Ruby syntax, package metadata, and gem packaging. It does not
boot OpenProject, compile Angular, or prove behavior/authorization. Add host
integration checks against the agreed OpenProject version before merging UI or
runtime features, and meaningful behavior tests as those features are added.

## Remote setup

The private repository is
<https://github.com/Notblup/openproject-mahabir-procurement>, configured as
`origin`. It contains `main`, the `prototype-baseline` tag, and the production
feature branch. Do not push local secrets or data. Inspect tracked files first.

The GitHub Actions workflow runs scaffold checks on pushes and pull requests.
Configure a ruleset for `main`: require pull requests, one
approval, resolution of review comments, and the `Plugin scaffold checks` check;
block force pushes/deletion. These are hosting settings and are not enforced by
this repository template. Add actual reviewer handles when known.

No repository author identity was configured at setup time. Foundation commits
use the automation identity `Codex <codex@openai.com>`; contributors should set
their own identity before authoring commits:

```bash
git config user.name "Your name"
git config user.email "Your Git email"
```
