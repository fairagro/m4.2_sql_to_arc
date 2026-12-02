# Spec Delta

## ADDED Requirements

### Requirement: Canonical View Name With Deprecated Alias

Each entity MUST be read from its canonical view name. When that view is absent and the deprecated alias exists, the
system MUST read the alias and emit a deprecation warning. When both exist, the system MUST read only the canonical
view.

Canonical names and deprecated aliases:

- `investigation` / `vInvestigation`
- `study` / `vStudy`
- `assay` / `vAssay`
- `contact` / `vContact`
- `publication` / `vPublication`
- `annotation_table` / `vAnnotationTable`

#### Scenario: Canonical view is used

- **WHEN** schema validation runs and both `investigation` and `vInvestigation` exist
- **THEN** rows are read from `investigation`
- **AND** no deprecation warning is emitted for that entity

#### Scenario: Deprecated alias still works

- **WHEN** schema validation runs and `contact` is absent but `vContact` exists
- **THEN** rows are read from `vContact`
- **AND** a deprecation warning names `vContact` and the canonical name `contact`

#### Scenario: Neither name exists

- **WHEN** schema validation runs and neither `assay` nor `vAssay` exists for a required view
- **THEN** validation fails as for a missing required view
