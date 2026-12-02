# Tasks

## 1. Canonical view names and deprecated aliases

- [ ] 1.1 Set each row model's `__view_name__` to the canonical lowercase name and add the deprecated `v*` alias, and
      verify the six pairs match design decision 1
- [ ] 1.2 Resolve the physical view once in schema validation (canonical wins, alias warns, neither name follows today's
      missing-view rule) and verify unit tests cover all three cases
- [ ] 1.3 Point streams and investigation counting at the resolved name, and verify a test or the stream query uses that
      name rather than a hard-coded `vInvestigation`
- [ ] 1.4 Rename views in `docs/sql_to_arc_database_views.md`, `docs/create_empty_views.sql`, and
      `dev_environment/demo.sql`, note the `v*` names as deprecated, and verify the docs name the canonical view and the
      alias

## 2. Optional ORCID and licence

- [ ] 2.1 Add optional `ContactRow.orcid`, map a non-empty value in `map_contact`, and verify unit tests for present,
      blank, and NULL ORCID
- [ ] 2.2 Add optional `InvestigationRow.licence`, call `SetLicenseFulltext` only when non-empty, and verify unit tests
      for a set licence and for the ARCtrl default when the value is empty
- [ ] 2.3 Add both columns to the view contract doc, empty-view SQL, and demo fixtures, and verify the doc marks them
      optional and tells operators to leave NULL when unknown

## 3. One assay row per identifier

- [ ] 3.1 Raise `DuplicateAssayRowError` for any second assay row with the same identifier, including study-link-only
      and exact duplicates, and verify builder tests fail those cases instead of merging
- [ ] 3.2 Remove the `duplicate_assay_rows` warning path and verify no test still expects a successful merge warning

## 4. Quality

- [ ] 4.1 Run `uv run ruff format --config ruff.toml` and `uv run ruff check --config ruff.toml` on the touched
      middleware files and verify both succeed
- [ ] 4.2 Run `uv run pytest middleware/sql_to_arc/tests/unit/ -v` and verify the suite passes

## Workflow follow-up

- Create the follow-up Task issue to remove deprecated `v*` view names once `GH_TOKEN` is available
  (`source ./scripts/set-dev-tokens.sh`).
- Archive this change after implementation review.
