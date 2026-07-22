# Frontend v3 evidence model

Authority, plan, observation, and verification are separate dimensions.

## Authorities

- BP/product owners decide goals, actors, business semantics, rules, scope, and acceptance.
- Frontend owns technical assessment, derived page/state plans, implementation slices, and current frontend code coordinates.
- API owners decide baseline transport contracts, fields, enums, errors, authorization, concurrency, and versions. Frontend may publish a proposal, not approve it.
- Repository, test, build, and runtime observations prove only the inspected implementation/revision.
- Governance providers own code rules. Planned/verified outputs and Anatomy must not restate those rules.

Conflicting authorities produce an explicit conflict and block the affected slice. Automation validates consistency; it never approves product or API authority.

## Planned vs verified

`10_planned` permits only future-facing coordinates and `planned/stale/missing` states. A planned filename or symbol is not evidence that code exists.

`20_verified` uses:

- `discovered`: a static scanner observed the coordinate but semantic ownership or behavior is not yet proven;
- `verified`: file/symbol hash plus applicable API/test/runtime evidence establishes the claim for the recorded repository revision and review range;
- `stale`: the claim was once valid but current evidence no longer matches;
- `missing`: the expected coordinate or behavior cannot be found.

Every verified module must close this chain:

```text
BP stable ID
→ user task/page/state
→ route/page/component/hook/store/API/schema coordinate
→ test evidence
→ runtime or acceptance evidence
→ reverse impact path
```

Static pattern matching cannot prove product meaning. The reconciliation step must preserve a reviewable mapping between stable business IDs and implementation coordinates.

## Evidence bundle

A post-development snapshot records at least:

- `blueprint_sha256`, `task_id`, `review_range`, and repository revision;
- canonical source digest and verification time;
- code coordinates with project-relative file, stable symbol, and content hash;
- frontend contract/API usage with operation digest;
- applicable test command/result/reference;
- build/browser/runtime acceptance reference;
- explicit drift, gaps, and evidence promotion decisions.

Do not store credentials, tokens, private payloads, unstable machine-absolute paths, or unbounded logs.

## Backend lifecycle

Backend handoff keeps two orthogonal states:

| Dimension | Values |
| --- | --- |
| authority | `proposal`, `confirmed`, `baseline`, `changed` |
| implementation | `planned`, `discovered`, `verified`, `stale`, `missing` |

A proposal can authorize contract-first frontend work. Only baseline plus integration evidence can pass P6.
