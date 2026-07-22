# what-bp-should-do adapter

Use for BP discovery, heterogeneous-source normalization, business-blueprint publication, formal business decisions, or maintenance of established BP facts.

1. Verify the package and the BP original/external locks.
2. Read the complete `components/what-bp-should-do/original/SKILL.md` before applying this adapter. Load `references/bp-machine-contract-v1.md` when compiling, validating a delta, or emitting maintenance evidence.
3. Load only references selected by the original entry. The historical external snapshot at `components/what-bp-should-do/external/log-20260710-02.md` is optional discovery evidence; never access its recorded import path at runtime and never treat it as project truth without source registration.
4. Restrict project writes to `outputs/bp/**` and task-local evidence assigned by PoMaster. Never write `.trellis/**`, frontend/backend outputs, or another component directory.
5. Compile with `components/what-bp-should-do/original/scripts/compile_bp_blueprint.py`; preserve its canonical business-payload hash. A source file hash is transport evidence only and must not replace the payload hash used by decision deltas.
6. Preserve the original evidence, six-dimensional status, approval/effectiveness, candidate/baseline, traceability, and business-readiness semantics. Never add pages, routes, UI states, API transport, code coordinates, physical tables, or cross-end technical readiness.
7. When frontend technical feedback requires a product decision, validate and publish the authoritative delta with `components/what-bp-should-do/original/scripts/validate_bp_decision_delta.py`. BP writes only the delta under `outputs/bp/30_publish/decision-deltas/**`. The consuming frontend runs `accept-delta` and owns its copied delta and hash-bound acceptance receipt under `outputs/frontend/00_input/decision-deltas/**`.
8. During PoMaster maintenance, recompile only when affected BP working facts changed, run `--check`, and emit `outputs/bp/30_publish/bp-maintenance-receipt.yaml` with `components/what-bp-should-do/original/scripts/emit_bp_maintenance_receipt.py`.

If the original component permits two incompatible delivery interpretations and no product owner has selected one, return `decision: blocked` instead of choosing for the user.
