# Frontend anatomy manual contract

## Source and product

`outputs/frontend-anatomy/**/*.yaml` and `outputs/frontend-anatomy/narratives/**/*.md` are the only editable sources. YAML files are JSON-compatible so the standard-library tools can parse them. `outputs/FRONTEND-ANATOMY.md` is a generated, read-only, self-contained view for a developer who has never seen the project.

Use structured files for verifiable facts and Markdown narratives for durable human explanation. Do not hide required understanding behind links to sidecars.

## Fixed chapter order

0. Document snapshot and trust boundary
1. Product overview
2. Five-minute navigation and local startup
3. Application shell, navigation, and routes
4. Roles, permissions, and visibility
5. Feature catalog and anatomy
6. Shared frontend capabilities
7. Data, state, and event flows
8. APIs and external dependencies
9. Codebase map
10. Tests, quality, and observability entry points
11. Build, release, and runtime diagnostics
12. Change impact and maintenance state
13. Appendix and traceability

The renderer fixes chapter order, ID sorting, anchors, UTF-8, and LF newlines. It includes no random timestamp, scan order, or machine-absolute path. `last_verified_at` changes only when a fact is actually re-verified.

## Required meaning

The manual distinguishes current implementation, intended behavior, gaps, conflicts, and deprecated paths. It records actual routes, commands, existing paths, export symbols, APIs, and tests as current coordinates, never as future placement rules.

Do not include coding style, naming rules, directory placement rules, generic test strategy, `MUST`/`SHOULD`, or general best practices. Link the reader to governance context only when rules are needed.

## Editing and compilation

Edit narrative text in `narratives/**/*.md`. Edit facts in the corresponding YAML and cite a source. Preserve stable IDs across moves or renames. Mark supersession rather than silently reusing an ID for a different meaning.

The generated header names the editable source and embeds a source digest and body digest. Validation detects both stale generation and direct edits. Rendering validates staged bytes before atomic replacement; a failure leaves the prior manual unchanged. If candidate bytes equal the current file, do not rewrite it.

## Human handoff gates

A new developer should be able to:

- explain the product, roles, and key journeys;
- start or accurately diagnose the project using documented commands and safe environment-variable names;
- locate a feature from route to exported symbol, API, and test;
- trace a user action through state and data flow;
- plan a small change and identify affected permissions, shared capabilities, contracts, and regression paths;
- recognize intended, unknown, conflicting, and deprecated facts.

If the project cannot support a gate, render the explicit gap, owner, and next step.

