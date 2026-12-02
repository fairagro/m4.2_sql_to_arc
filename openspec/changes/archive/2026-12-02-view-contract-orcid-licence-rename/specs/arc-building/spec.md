# Spec Delta

## ADDED Requirements

### Requirement: Map Contact ORCID

When the contact view provides a non-empty ORCID, the mapped person MUST carry that ORCID. A blank or NULL ORCID MUST
leave the person without an ORCID.

#### Scenario: ORCID present

- **WHEN** a contact row has a non-empty ORCID value
- **THEN** the person serialized for that contact includes that ORCID

#### Scenario: ORCID absent

- **WHEN** a contact row has a blank or NULL ORCID
- **THEN** the person serialized for that contact has no ORCID

### Requirement: Map Investigation Licence

A non-empty licence value from the investigation view MUST become the ARC package licence text. A blank or NULL licence
MUST leave the ARCtrl default licence text `ALL RIGHTS RESERVED BY THE AUTHORS`.

#### Scenario: Licence set from the view

- **WHEN** an investigation row has a non-empty licence value
- **THEN** the serialized ARC package licence text equals that value

#### Scenario: Licence omitted

- **WHEN** an investigation row has a blank or NULL licence
- **THEN** the serialized ARC package licence text is `ALL RIGHTS RESERVED BY THE AUTHORS`

## MODIFIED Requirements

### Requirement: Conflicting Duplicate Assay Metadata

A second assay row with the same `identifier` within one investigation MUST raise `DuplicateAssayRowError` and fail the
investigation build. This includes rows that differ only in `study_ref`, rows that differ in other fields, and exact
duplicate rows. Study links for one assay MUST come from the JSON array on the single row.

#### Scenario: Conflicting duplicate assays

- **GIVEN** two assay rows with the same identifier but differing titles
- **WHEN** assays are registered
- **THEN** `DuplicateAssayRowError` is raised
- **AND** the investigation build fails

#### Scenario: Study links split across rows

- **GIVEN** two assay rows with the same identifier and the same metadata except `study_ref`
- **WHEN** assays are registered
- **THEN** `DuplicateAssayRowError` is raised
- **AND** the investigation build fails
- **AND** study links are not merged

### Requirement: Surface Non-Fatal Accommodations As Structured Warnings

When the builder applies a non-fatal view-shape accommodation (for example plain `study_ref`) and still produces a
complete ARC for the investigation, it MUST record a structured warning payload for that event (stable kind +
human-readable message) in addition to any log line. A second assay row for an identifier that is already registered
MUST abort the build and MUST NOT be emitted as a warning.

#### Scenario: Plain study_ref coerced

- **GIVEN** assay rows whose `study_ref` is a plain study id (not a JSON array) and metadata otherwise valid
- **WHEN** the investigation ARC is built successfully
- **THEN** the build result includes at least one structured warning describing the plain `study_ref` accommodation
- **AND** the ARC JSON is still produced

#### Scenario: Duplicate assay rows merged

- **GIVEN** duplicate assay rows for the same identifier that differ only in study linkage
- **WHEN** the investigation build runs
- **THEN** the build fails with `DuplicateAssayRowError`
- **AND** study links are not merged
- **AND** no successful ARC JSON is returned for that investigation

#### Scenario: Conflicting duplicates still fail

- **GIVEN** duplicate assay rows, including rows that differ only in study linkage, or duplicate study rows with
  conflicting non-link metadata
- **WHEN** the build runs
- **THEN** the build fails with the existing duplicate-row error
- **AND** no successful ARC JSON is returned for that investigation

## REMOVED Requirements

### Requirement: Duplicate Assays With Matching Metadata

**Reason**: n:m study links belong in one JSON array on a single assay row. Merging extra rows hid exports that violated
that contract. **Migration**: Emit one assay row per identifier. Put every study id in `study_ref` as a JSON array. A
second row for the same identifier fails the investigation.
