# Proposal

## Why

The view contract is about to grow two optional fields (ORCID on contacts, package licence on the investigation) and
move to unprefixed view names, while operators still publish the current `v*` views. At the same time the converter
still merges several assay rows that share an identifier and differ only in `study_ref`, which contradicts the
JSON-array link contract in issue #78.

## What Changes

- Add optional `orcid` on the contact view and map a non-empty value to `Person(orcid=…)`. Blank or NULL leaves ORCID
  unset. A missing column keeps today's optional-column warning and default.
- Add optional `licence` on the investigation view and map a non-empty value to `ARC` licence full text
  (`SetLicenseFulltext`). Blank or NULL keeps the ARCtrl default `ALL RIGHTS RESERVED BY THE AUTHORS`. The value is the
  ARC package licence, not a separate file licence.
- Accept both canonical names (`investigation`, `study`, `assay`, `contact`, `publication`, `annotation_table`) and the
  current names (`vInvestigation`, `vStudy`, `vAssay`, `vContact`, `vPublication`, `vAnnotationTable`). Canonical wins
  when both exist. Using a deprecated name logs a deprecation warning. Removing the old names is a follow-up issue, not
  this change.
- **BREAKING:** Stop merging duplicate assay rows that share an identifier. One assay identifier is one row; n:m study
  links stay a JSON array in `study_ref`. A second row for the same identifier fails that investigation, including when
  the only difference is study linkage.
- Update `docs/sql_to_arc_database_views.md`, empty-view SQL, and demo fixtures together with the row models.

## Capabilities

### New Capabilities

<!-- none -->

### Modified Capabilities

- `database-access`: Resolve each entity from its canonical view name, with the current `v*` name as a deprecated alias.
- `arc-building`: Map contact ORCID and investigation licence when present; reject multi-row assay identifiers instead
  of merging study links.

## Impact

- Code: `models.py` (view names, `ContactRow.orcid`), `database.py` (name resolution), `mapper.py` (`Person.orcid`),
  `builder.py` (licence on `ARC`, delete assay-row merge).
- Contract docs and fixtures: `docs/sql_to_arc_database_views.md`, `docs/create_empty_views.sql`,
  `dev_environment/demo.sql`.
- Specs: `openspec/specs/database-access/`, `openspec/specs/arc-building/` (including the duplicate-assay and
  structured-warning requirements).
- Tests: mapper, builder, and schema-validation coverage for ORCID, licence, alias deprecation, and rejected duplicate
  assay rows.
- Operators: exports that repeat an assay row per study link must aggregate `study_ref` into one JSON array before the
  next converter release. Old view names keep working until the follow-up removes them.

## Non-goals

- Dropping the deprecated `v*` names in this change (follow-up issue).
- A licence column on study or assay, or a downloadable licence file.
- ORCID checksum / URL normalisation.
- Removing plain-text single-id `study_ref` coercion, native JSON `roles` coercion, or identical duplicate `vStudy` row
  skipping.
- Issue #368 does not add a config-file licence override.
- Issue #76 / #77 data repairs, #361 `datePublished`, and #358 metadata-quality discussion.
