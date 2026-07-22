# Backend contract response

The receiver reads one persisted `frontend-backend-contract` and never changes
it. A response is valid only while all of these values match the current
proposal: stable contract ID, proposal version, proposal semantic SHA-256,
exact `contract.yaml` byte SHA-256, candidate OpenAPI SHA-256, blueprint hash,
and reviewed feature/operation IDs.

Backend-owned files are:

```text
outputs/handoffs/backend-to-frontend/
├─ source/response.yaml
├─ response.yaml
├─ BACKEND-TO-FRONTEND.md
└─ sync-receipts/<task-id>.yaml
```

`source/response.yaml` is maintained through the component's `prepare`
command. The other files are deterministic outputs and must not be edited
directly. All mutating commands require `--confirm`; a repeated current run
must preserve bytes and modification times.

Before either command can accept a proposal, the receiver recomputes the
canonical contract, candidate OpenAPI, and Markdown from the current frontend
source plus the proposal's producer task/review context, and verifies the
persisted frontend sync receipt. A self-consistent copied or hand-authored
contract is insufficient.

`confirmed` approves only the explicitly bound scope. `baseline` additionally
pins an authoritative API source/version/hash. `changed` additionally records
the previous version, impact, compatibility, migration coordination, and
rollback. `needs-change` and `rejected` require reasons. Intake/review records
do not grant authority.

Architecture decision IDs are a separate scope list. Accepting an ADR does not
approve endpoints or fields, and approving transport does not select code
organization, rendering, state, UI composition, deployment, repository,
adaptation, realtime, or domain-rule placement. The response always records
`business_truth_effect: none`.

An `architecture-owner` response may confirm or change only an
architecture-only partial scope. It cannot confirm, baseline, or change API
feature/operation scope. Conversely, accepted or superseded architecture
records require an architecture-owner response and cannot share a transport
authority scope.
