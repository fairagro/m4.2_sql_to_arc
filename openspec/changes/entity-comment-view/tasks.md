## 1. Documentation

- [ ] 1.1 Document the `comment` view contract in `docs/sql_to_arc_database_views.md` (columns, target keys, optional
      `row_index`, missing-view behaviour)
- [ ] 1.2 Note in docs/design that OntologyAnnotation comments and ARC-level Comments (alias of Investigation) are out
      of scope

## 2. Database access

- [ ] 2.1 Add `CommentView` (or equivalent) row model for the `comment` view
- [ ] 2.2 Stream `comment` rows for the current investigation; treat missing view as non-fatal empty
- [ ] 2.3 Apply stable order: prefer `row_index` ascending (nulls last), else encounter order
- [ ] 2.4 Extend empty/demo SQL fixtures with a stub `comment` view

## 3. ARC building

- [ ] 3.1 Attach streamed comments to Investigation, Study, Assay, Person, Publication via ARCtrl `Comment`
- [ ] 3.2 Resolve `target_type` / `target_ref` per design; warn+skip on unknown or unmatched targets
- [ ] 3.3 Keep config `RDI URL` Comment; skip append when a view comment already uses that name
- [ ] 3.4 Unit tests: order via `row_index`, five target types, unmatched skip, RDI URL dedupe, missing view

## 4. Verification

- [ ] 4.1 Run unit tests for builder/database comment paths
- [ ] 4.2 Run targeted quality checks on touched Python (ruff, mypy as needed)
