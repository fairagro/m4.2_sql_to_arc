# Design

## Context

See proposal.md for why. Today each `BaseRow` has one `__view_name__` (`vInvestigation` and the other `v*` names).
`SchemaValidator` and the stream methods use that string directly. Assay registration merges a second row when metadata
matches and only `study_ref` differs (`duplicate_assay_rows`). Licence is never set, so RO-Crate keeps the ARCtrl
default. `Person` is built without `orcid`.

Module rule: SQL stays in `database.py`. `builder.py` and `mapper.py` do not import `database`.

## Goals / Non-Goals

**Goals:**

- Resolve one physical view per entity before streaming.
- Map the two new optional columns with the existing optional-column warning path.
- Make a second assay row a hard failure.

**Non-Goals:**

- See proposal.md. In particular, plain-text `study_ref` coercion and identical `vStudy` duplicate skipping stay.

## Decisions

1. **Canonical name plus deprecated alias on the row model — reasoning:** chose two class attributes over a runtime
   config map because the pairs are part of the view contract, not operator config. `__view_name__` becomes the
   canonical name (`investigation`, `study`, `assay`, `contact`, `publication`, `annotation_table`). A second attribute
   holds the deprecated name (`vInvestigation`, …). Streams and `count_investigations` use the name chosen at
   validation, not a fresh lookup per batch.

2. **Prefer the canonical view when both exist — reasoning:** chose “read canonical only” over concatenating both
   because a union would duplicate investigations. Existence is checked in `SchemaValidator` (inspect / the same
   missing-view path used today). One deprecation warning per entity that falls back to the alias. No warning when the
   canonical view is present.

3. **Optional columns `orcid` and `licence` — reasoning:** chose the existing optional-column behaviour (warn, default
   `None`) over failing when the column is missing, so current views keep converting. `ContactRow.orcid` and
   `InvestigationRow.licence` are `str | None` spec fields. Whitespace-only values are treated as empty. `map_contact`
   passes `orcid` only when the stripped value is non-empty. After `ARC.from_arc_investigation(...)`, a non-empty
   investigation licence calls `SetLicenseFulltext`. Empty licence does not call it, leaving
   `ALL RIGHTS RESERVED BY THE AUTHORS`.

4. **Any second assay row fails — reasoning:** chose deleting the merge over warning, because issue #78 keeps JSON-array
   `study_ref` as the only n:m encoding. `_add_assays_to_arc` raises `DuplicateAssayRowError` as soon as the identifier
   is already registered. `study_ref` is no longer excluded from the conflict comparison; the field list on the error
   still names what differed, and an exact duplicate reports the identifier with an empty or explicit “duplicate row”
   field list so the failure stays diagnosable. Remove the `duplicate_assay_rows` warning kind. Leave plain-text
   `study_ref` coercion in place.

5. **Docs and demo use canonical names — reasoning:** chose updating `docs/sql_to_arc_database_views.md`,
   `docs/create_empty_views.sql`, and `dev_environment/demo.sql` to the new names, with a short deprecation note for the
   `v*` aliases, over keeping the docs on the old names. Alias behaviour is covered by unit tests, not by the demo
   dataset.

## Risks / Trade-offs

- [Edaphobase-style repeated assay rows start failing the investigation] → The error names the assay id. Operators
  aggregate `study_ref` into one JSON array. This is the intended break.
- [Both names exist but differ] → Canonical wins and the alias is ignored, so stale `v*` rows are silently unused. The
  deprecation note tells operators to drop the alias when the canonical view is live.
- [Quoted camel-case vs folded lowercase] → Canonical names are the unquoted lowercase identifiers. Alias lookup keeps
  the current camel-case strings (`vInvestigation`, `vAnnotationTable`).
- [`Person(orcid=…)` kwarg must match the installed arctrl] → Confirm against the environment during apply; issue #364
  states the constructor accepts `orcid`.

## Migration Plan

- Ship converter, docs, and demo together. Old view names keep working with a warning.
- Rollback is reverting the release. No data migration in this repo.
- A follow-up issue removes the alias attributes, the fallback, and the deprecation warning. Creating that GitHub issue
  waits on `GH_TOKEN` (`source ./scripts/set-dev-tokens.sh` in a terminal).

## Open Questions

None.
