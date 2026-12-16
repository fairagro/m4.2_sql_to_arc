## ADDED Requirements

### Requirement: Attach Streamed Comments To Target Entities

The builder MUST attach each streamed `comment` row as an ARCtrl `Comment(name=…, value=…)` on the targeted entity:
Investigation, Study, Assay, Person (contact), or Publication. Rows MUST be applied in `row_index` ascending order when
indices are present; otherwise in stream order. Unknown or unmatched `target_type` / `target_ref` pairs MUST be skipped
with a warning and MUST NOT fail the investigation build.

#### Scenario: Investigation comments

- **GIVEN** comment rows with `target_type` investigation for the current investigation
- **WHEN** the ARC is built
- **THEN** each pair appears on Investigation `.Comments` in order

#### Scenario: Study, assay, contact, and publication comments

- **GIVEN** comment rows targeting a study, assay, contact, or publication that exists in the build
- **WHEN** entities are assembled
- **THEN** each pair appears on that entity’s `.Comments` list

#### Scenario: Unmatched target skipped

- **GIVEN** a comment row whose `target_ref` does not match any built entity of that `target_type`
- **WHEN** comments are applied
- **THEN** a warning is logged and the row is skipped

### Requirement: Preserve RDI URL Investigation Comment

When `rdi_url` is configured and non-empty, the builder MUST still attach Investigation Comment `RDI URL` with that
value. If view comments already include a Comment named `RDI URL`, the builder MUST NOT append a second Comment with
that name (view value wins).

#### Scenario: RDI URL with no view comments

- **GIVEN** a non-empty configured `rdi_url` and no investigation view comments
- **WHEN** the ARC is built
- **THEN** Investigation Comments include exactly one `RDI URL` Comment with the configured URL

#### Scenario: View already supplies RDI URL

- **GIVEN** a view comment named `RDI URL` and `rdi_url` is also set
- **WHEN** the ARC is built
- **THEN** Investigation Comments contain a single `RDI URL` Comment (the view value)
