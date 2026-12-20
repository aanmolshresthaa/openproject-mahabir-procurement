# Procurement production architecture — draft for discussion

Status: proposed design, based on inspection of the existing prototype. No production implementation or deployment is implied by this document.

## 1. Scope and constraints

Users manage procurement from their existing OpenProject session and project/work-package views. Requests can attach to any work package representing a milestone, task, or subtask. Procurement owns its records, history, attachments, and notifications in separate storage.

The initial workflow remains requester → selected reviewer → selected approver → fixed procurement mailbox, including revision and rejection. HOD and Dean are people/organizational roles; they are not hard-coded application roles.

Initial delivery covers request recording and approvals. Purchase orders, receiving, invoices, payments, and actual spend require separate business requirements.

## 2. Proposed components

```mermaid
flowchart TD
    B[Browser: existing OpenProject session] --> E[HTTPS reverse proxy]
    E --> OP[OpenProject and thin procurement plugin]
    OP --> ODB[(Existing OpenProject database)]
    OP -->|Authenticated internal requests| P[Procurement application]
    P --> PDB[(Procurement PostgreSQL)]
    P --> F[Private attachment storage]
    OP -->|Initial synchronous mail adapter| SMTP[Company SMTP server]
```

Use one procurement backend deployment with modules for requests, approvals, audit, notifications, attachments, and reporting. Keep the existing Ruby integration and FastAPI backend as the starting stack, subject to audit; extra services, Redis, and Kubernetes are not initial requirements.

| Component | Owns |
|---|---|
| OpenProject | Login/session, users, project membership, work packages, hierarchy |
| Thin plugin | Native navigation/tab/counts, session and CSRF validation, current OpenProject permissions, trusted context, initial email adapter |
| Procurement application | Workflow rules, procurement permissions, validation, transactions, revision history, notification intent, reporting |
| Procurement PostgreSQL | All procurement state and references to OpenProject IDs |
| Private file storage | Procurement attachments; access only through authorized application routes |
| HTTPS proxy | Public entry point and TLS termination |

The browser uses the OpenProject origin for all procurement actions, including attachment access. Render procurement UI within the work-package tab and project navigation. A same-origin iframe can remain for the first release if it meets usability and accessibility acceptance criteria.

## 3. Meaning of zero writes

The proposed plugin contract is: no procurement migrations, tables, model saves, work-package updates, native notification records, or queued jobs in OpenProject's database. OpenProject itself continues its ordinary writes for sessions, login, jobs, and normal project management.

The external procurement application receives no OpenProject database credentials or network access to that database. Its only source of OpenProject context is the authenticated integration.

A plugin executes inside OpenProject, whose process already has database write access. Therefore plugin read-only behavior is a code/test contract, not database-enforced isolation. A strict requirement that all custom code be technically incapable of writing needs a different integration boundary: an external application using constrained read access and a separately validated way to embed UI/session context. Compatibility and seamless login for that alternative must be investigated before choosing it.

Tests should detect procurement code writing OpenProject records, but do not describe tests as a substitute for database access controls. This isolation choice needs agreement with Mahavir Shree International before finalizing the architecture.

## 4. Identity, access, and one request's journey

1. User opens a work package with their existing OpenProject session.
2. Plugin verifies login and current permission to view that specific work package. Project membership alone is not assumed sufficient.
3. For mutations, plugin verifies CSRF and resolves the canonical project/work-package references. On existing requests, resolve the stored references through an authenticated internal lookup before checking access; do not trust browser-supplied replacements.
4. Plugin sends a short-lived signed context bound to the actor, exact resource, operation, and request body. It includes issuer, audience, expiry, and request ID; keys support rotation. The backend authenticates the integration and validates this context.
5. Backend verifies procurement access: requester, assigned reviewer/approver, or an explicitly granted procurement role. OpenProject administrators do not implicitly receive approval authority.
6. Backend locks/checks the request version, applies an allowed state change, and atomically saves the request, immutable revision/event, and notification intent in its own database.
7. The response refreshes the request and badges. SMTP success/failure is recorded separately from business approval status.

Reads, comments, exports, attachments, counts, and project reports use the same access boundary as mutations. Existing assignment does not override loss of OpenProject access. Permission checks fail closed if current context cannot be verified.

Reviewers/approvers must be validated server-side against current eligible project users. Whether a person may approve their own request or occupy multiple approval steps is a business decision, not a UI assumption.

## 5. Procurement state and history

Retain explicit transitions: draft → in review → reviewed → approved → handed to procurement. Reviewer and approver can request changes or reject at their respective stages. Requester edits a draft/revision and resubmits. The exact transition matrix is a separate acceptance-test specification.

Persist these concepts in the procurement database using versioned migrations:

- Request: project/work-package references, requester, assignments, workflow state, currency, timestamps, concurrency version.
- Items: description, decimal quantity, unit, decimal estimated unit rate; totals computed by the backend with explicit rounding.
- Submitted revision: immutable snapshot of items, assignments, relevant task/person labels, currency, and totals. Approval records identify the exact submitted revision.
- Audit events/comments: actor, action, timestamp, revision, before/after details where applicable. Readable timeline is a view over these records.
- Attachments: private storage key, original name, type, size, checksum, uploader, revision linkage, and validation state.
- Notifications/deliveries: intended recipient, event, action link, attempts, status, and errors.
- Idempotency records: bind retries of a mutation to the same actor, command, payload, and result.

Changes to content after submission require a new approval cycle. Historical snapshots survive OpenProject renames/deactivation/deletion; present access remains subject to the configured access policy. Missing source resources must have an explicit archival-access policy before production.

Use transaction locks plus version checks to reject conflicting edits. Restrict the runtime database role from modifying audit/revision history; migrations use a separate role. These controls do not make history tamper-proof against database administrators.

## 6. Notifications and email

Keep the dedicated Procurement inbox and badges. Their records live in the procurement database; initial badge refresh can use bounded polling. Native OpenProject notification-panel entries are excluded under the no-custom-records contract.

The user's latest approved implementation sends through the plugin's Action Mailer with `deliver_now`. Retain that as the initial mail transport; set timeouts and store delivery outcomes in procurement storage. Record notification intent with the workflow transaction so a failed send is visible and retryable. Do not set business status to "sent" merely because the SMTP attempt began. SMTP acceptance is not proof of delivery to a mailbox.

A background dispatcher using the procurement database is a proposed later reliability improvement, not an approved replacement for synchronous delivery. It could still invoke a constrained internal mail adapter with `deliver_now` and keep job persistence outside OpenProject. Retries must account for duplicate email when acceptance succeeds but acknowledgement is lost.

## 7. Project reporting

Show request totals and connected work packages within OpenProject's project and work-package views. Label estimated requested value and estimated approved value separately. Actual spend is unavailable until invoices/payment data are added.

When rolling up a milestone or parent task, count each request exactly once across its subtree. Do not add parent aggregates to child aggregates. Keep different currencies separate unless an explicit exchange-rate policy is adopted.

## 8. Deployment and failure boundaries

Start with a Linux host and Docker Compose for the custom components, connecting to Mahavir Shree International's existing OpenProject deployment. Adapt integration packaging to their installation; verify the exact installed OpenProject version before changing images or plugin assets. Existing local 17.0.2 is a prototype baseline, not evidence of the client's version or a production security baseline.

Expose the HTTPS entry point only. Internal API, databases, attachment storage, and SMTP credentials remain private. Back up procurement PostgreSQL and files consistently, test restoration, and retain a rollback path for plugin releases. The existing OpenProject environment retains its own backup procedure.

Procurement unavailability should show a bounded error in its tab and leave ordinary OpenProject navigation usable. OpenProject context failure blocks protected procurement operations. Mail failure leaves the recorded approval intact and marks the notification for attention/retry.

## 9. Verified prototype gaps to address

- `proxy_api` disables CSRF and forwards arbitrary paths; several routes lack object-level OpenProject authorization.
- FastAPI trusts actor IDs in payloads; there is no authenticated server-to-server context.
- Request state is read before update without locking/version checks.
- Current history contains edit diffs and transition data, but not complete immutable submitted/approved revisions.
- Email runs after transition and failure is only logged; no delivery ledger or retry path exists.
- Current schema is bootstrap SQL, with no migration history; there are no automated tests in the inspected repository.
- Attachments, explicit currency rules, production HTTPS configuration, and tested recovery are pending.

## 10. Decisions to confirm next

1. Is plugin-enforced read-only behavior acceptable, or must every custom component have database-enforced read-only access to OpenProject?
2. What exact OpenProject version, edition, authentication, and installation method does Mahavir Shree International run?
3. Can the same person request/review/approve; who can view others' requests; who may reassign reviewers and recover orphaned requests?
4. Does initial production retain synchronous email, and what retry/operational workflow is acceptable?
