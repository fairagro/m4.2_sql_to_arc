# ARC Building

## Purpose

Transform pre-fetched database rows into a valid ARC RO-Crate JSON-LD document for a single investigation. Runs in an
isolated worker process; must be stateless and side-effect-free.

## Requirements

### Requirement: Accept ArcBuildData Bundle

The builder MUST accept a self-contained `ArcBuildData` bundle (investigation plus related studies, assays, contacts,
publications, annotations, comments).

#### Scenario: Complete bundle provided

- GIVEN a fully populated `ArcBuildData` for one investigation
- WHEN the build starts
- THEN all entities in the bundle are available without further I/O

### Requirement: Map Investigation

The builder MUST map `InvestigationRow` → `ArcInvestigation` and wrap it in an `ARC`.

#### Scenario: Valid investigation row

- GIVEN a valid `InvestigationRow`
- WHEN mapping runs
- THEN an `ArcInvestigation` is created and wrapped in an `ARC`

### Requirement: Map And Register Studies

The builder MUST map each `StudyRow` → `ArcStudy` and register it in the ARC.

#### Scenario: Multiple studies

- GIVEN several `StudyRow` entries for the investigation
- WHEN studies are added
- THEN each becomes an `ArcStudy` registered on the ARC

### Requirement: Map Assays And Link Studies

The builder MUST map each `AssayRow` → `ArcAssay`, register it in the ARC, and link it to studies via `study_ref`
(supports a single ID or a JSON array).

#### Scenario: Assay linked to one study

- GIVEN an assay with a plain-text single study ID in `study_ref`
- WHEN the assay is registered
- THEN it is linked to that study

#### Scenario: Assay linked to multiple studies

- GIVEN `study_ref` is a JSON array string of study IDs
- WHEN the assay is registered
- THEN it is linked to every referenced study

### Requirement: Map Contacts By Target

The builder MUST map each `ContactRow` → `Person` and attach it to investigation, study, or assay depending on
`target_type`.

#### Scenario: Contact targets a study

- GIVEN a contact with `target_type` study and a valid target ref
- WHEN contacts are added
- THEN a `Person` is attached to that study

### Requirement: Map Publications By Target

The builder MUST map each `PublicationRow` → `Publication` and attach it to investigation or study depending on
`target_type`.

#### Scenario: Publication targets investigation

- GIVEN a publication with `target_type` investigation
- WHEN publications are added
- THEN it is attached to the investigation

### Requirement: Build Annotation Tables

The builder MUST build `ArcTable` objects from flat annotation rows and attach them to the correct study or assay.

#### Scenario: Annotation rows for a study table

- GIVEN flat `vAnnotationTable` rows for one study table
- WHEN tables are built
- THEN an `ArcTable` is attached to that study

### Requirement: Serialize To RO-Crate JSON-LD

The builder MUST serialize the finished ARC to a JSON-LD string via `arc.ToROCrateJsonString()`.

#### Scenario: Successful serialization

- GIVEN a fully assembled ARC
- WHEN serialization runs
- THEN a JSON-LD string is returned

### Requirement: Explicit Cleanup After Serialize

The builder MUST explicitly free ARC objects and call `gc.collect()` before returning.

#### Scenario: After ToROCrateJsonString

- GIVEN serialization completed
- WHEN the worker prepares to return
- THEN ARC objects are deleted and `gc.collect()` is called

### Requirement: No Database Or Processor Imports

The builder MUST NEVER import `database`, `processor`, or `config`; inputs arrive as pure Pydantic data.

#### Scenario: Worker module imports

- GIVEN `builder.py` / `mapper.py` are loaded in a worker
- WHEN import graph is inspected
- THEN they do not import `database`, `processor`, or `config`

### Requirement: Plain-Text Study Ref Coercion

A plain-text `study_ref` (single study ID, not a JSON array) MUST be coerced to a one-element array, logging one
aggregated warning per investigation (with assay count).

#### Scenario: Non-JSON study_ref

- GIVEN `study_ref` is a bare study ID string
- WHEN the assay is linked
- THEN it is treated as a one-element list
- AND an aggregated warning is logged

### Requirement: Native JSON Roles Coercion

Native JSON `roles` on `vContact` (parsed list from the DB driver, not a JSON string) MUST be coerced to a JSON string,
logging one aggregated warning per investigation (with contact count).

#### Scenario: roles arrives as a list

- GIVEN `roles` is a native list from the driver
- WHEN the contact is mapped
- THEN it is coerced to a JSON string
- AND an aggregated warning is logged

### Requirement: Missing Contact First Name

Missing `first_name` on `vContact` MUST use an empty given name at serialization and log one aggregated warning per
investigation (with contact count).

#### Scenario: Contact without first_name

- GIVEN a contact row with null/missing `first_name`
- WHEN the person is serialized
- THEN an empty given name is used
- AND an aggregated warning is logged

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

### Requirement: Assays Without Studies Warning

If an investigation has assays but no studies, the builder MUST log a warning.

#### Scenario: Orphan assays

- GIVEN assays exist and studies are empty
- WHEN the ARC is built
- THEN a warning is logged
- AND build continues as far as possible

### Requirement: Unknown Column Type Skipped

An unknown annotation column type MUST be skipped with a warning.

#### Scenario: Unsupported column_type

- GIVEN an annotation column with an unknown `column_type`
- WHEN the table is built
- THEN that column is skipped
- AND a warning is logged

### Requirement: Missing Annotation Target Skipped

If an annotation table targets a study/assay identifier that does not exist in the current investigation's data, the
table MUST be skipped with a warning.

#### Scenario: Dangling target_ref

- GIVEN annotation rows targeting a non-existent study ID
- WHEN tables are attached
- THEN the table is skipped
- AND a warning is logged

### Requirement: Unknown Contact Or Publication Target

A contact or publication with an unknown `target_type` MUST NOT be attached anywhere; a warning MUST be logged.

#### Scenario: Invalid target_type

- GIVEN a contact with an unrecognized `target_type`
- WHEN contacts are added
- THEN it is not attached
- AND a warning is logged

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

### Requirement: Ontology Source References From View Triples

When building an ARC, the system MUST create `OntologyAnnotation` objects only from ontology triples present in the
database views (term/uri/version fields, including contact role JSON). It MUST NOT invent annotation terms or URIs when
those fields are absent. When a triple includes a term-accession URI from which an ontology source short name can be
derived and includes an ontology version string, the system MUST register a corresponding `OntologySourceReference` on
the investigation (unique per source name and version) and MUST set the annotation’s TermSourceREF (`tsr`) to that
source name. When the source short name cannot be derived, the system MUST leave `tsr` empty and MUST NOT invent a
source name.

#### Scenario: Versioned URI yields OSR and tsr

- **GIVEN** a view ontology triple with a non-empty term, an OBO-style term-accession URI, and a non-empty version
- **WHEN** the ARC is built
- **THEN** an `OntologySourceReference` with that derived source name and version is present on the investigation
- **AND** the corresponding `OntologyAnnotation.tsr` equals that source name

#### Scenario: Missing term does not invent an annotation

- **GIVEN** an ontology triple with no term name
- **WHEN** mapping runs
- **THEN** the system does not invent a term or URI for that field
- **AND** behaviour matches the existing empty-annotation path

#### Scenario: Unparseable URI does not invent a source name

- **GIVEN** a triple with a URI that does not yield a source short name under the documented derivation rules
- **WHEN** mapping runs
- **THEN** `tsr` is empty
- **AND** no invented `OntologySourceReference` name is registered for that annotation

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
