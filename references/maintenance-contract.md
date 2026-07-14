# Maintenance contract

Run maintenance from current Trellis task facts and an explicit diff/review range, not chat memory. Each component receipt records `component_id`, `load_state`, nullable `decision`, reviewed paths, affected stable IDs, changed outputs, validations, evidence, reason, and blockers.

Only a loaded component has a decision. Preserve unchanged human-confirmed content and stable IDs. Update existing authoritative artifacts in place; do not create parallel BP, anatomy, API, or issue ledgers.

An aggregate must list all five slots, reject missing receipts and output-owner conflicts, and remain blocked if any loaded component is blocked. Identical task/diff and document state must produce no content change.

PoMaster maintenance covers non-spec BP, anatomy, handoff, and navigation artifacts. Native `trellis-update-spec` exclusively performs implementation-aftercare for `.trellis/spec/**`.
