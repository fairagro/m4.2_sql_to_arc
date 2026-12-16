## ADDED Requirements

### Requirement: Comment View For Entity Comments

The system MUST read an optional `comment` view whose rows attach name/value Comments to Investigation, Study, Assay,
Person (contact), or Publication. Column layout remains in `docs/sql_to_arc_database_views.md`. When the view is absent,
schema validation MUST warn and skip it (same posture as other optional related views).

#### Scenario: Comment rows present

- **WHEN** the `comment` view exists and returns rows for an investigation batch
- **THEN** those rows are available for attaching to the targeted entities

#### Scenario: Comment view absent

- **WHEN** neither a canonical `comment` view nor a configured alias exists
- **THEN** validation logs a warning naming `comment` and skips that view
- **AND** builds proceed with no view-supplied comments

### Requirement: Comment Rows Identify Target And Order

Each `comment` row MUST identify the owning investigation, the target entity type and reference, and the Comment `name`
and `value`. An optional `row_index` MUST control attachment order within a target when present: lower index first. When
`row_index` is `NULL` for all rows of a target, the converter MUST preserve stream encounter order only (no additional
sort guarantee).

#### Scenario: Ordered comments via row_index

- **WHEN** two comment rows for the same target have `row_index` 0 and 1
- **THEN** the entity’s Comments list receives them in that index order

#### Scenario: Null row_index

- **WHEN** comment rows for a target omit `row_index`
- **THEN** Comments are appended in the order rows were streamed
