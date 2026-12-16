# Connect a database to SQL-to-ARC

This manual describes what to do to prepare an existing SQL database to work with SQL-to-ARC

## Basic Concepts

ARCs are based on the [ISA](https://isa-specs.readthedocs.io/en/latest/index.html) standard. So it adopts the ISA
concepts. ISA stands for 'investigation', 'study', 'assay' which are the main concepts of ISA.

An **Investigation** is the _top-level project context_. It represents a broader research initiative or question.

- **Purpose:** Captures the overall aim, contributors, and high-level metadata.
- **Example:** A multi-year project studying plant responses to environmental stress.

A **Study** is a _focused experiment_ or a specific part of the investigation.

- **Purpose:** Describes the subject(s) of the research (e.g., plants, genotypes), the experimental design, and
  conditions.
- **Example:** A greenhouse experiment testing drought tolerance in three wheat cultivars.

An **Assay** describes the _analytical measurements_ or data-generating activities within a study.

- **Purpose:** Documents how samples were analyzed, including protocols, technologies, and measured variables.
- **Example:** RNA-seq analysis of leaf samples to assess gene expression under drought stress.

An ARC builds up a provenence graph that describes a workflow from the "green field" to measured data. We call each node
in this graph a **protocol**. Protocols define **inputs** and **outputs**. The input of one protocol can be connected to
the output of another one to create an edge in the graph. Studies and assays comprise an arbitary number of protocols.

Many of the concepts are backed by an ontology annotation. We represent an ontology annotation by three fields: an
arbitrary name, a termAccession URI - e.g. <http://purl.obolibrary.org/obo/AGRO_00000373> - and the ontology version
(like the date when the termAccession URI has been accessed). Specifying the name without ontology term and version
means 'there is a yet unknown ontology reference', the actual ontology URI can then be added in a later postprocessing
step. Omitting the name field means 'there is no ontology reference at all', the other two fields will be disregarded,
even if filled in. The version field can always be omitted.

In addition to the mentioned concepts there are further ones. Please refer to the ARC and ISA docs for details.

## Database Preparations

In order for SQL-to-ARC to access the metadata in a database, views have to be created in it that represent the ARC/ISA
concepts.

All the following views have to be present, conforming to the specified column layout.

The investigation is the main view. Each investigation can be seen as 'dataset' and will be converted into a single ARC.
All other views directly or indirectly enrich the investigations/datasets.

Any view may be empty, if the corresponding data is not available. If a view contains data, all required fields have to
be specified. Fields that are not required may contain `NULL`.

## Views

Canonical view names are `investigation`, `study`, `assay`, `contact`, `publication`, `comment`, and `annotation_table`.
The previous names `vInvestigation`, `vStudy`, `vAssay`, `vContact`, `vPublication`, and `vAnnotationTable` are
deprecated. SQL-to-ARC still reads a deprecated name when the canonical view is absent and logs a deprecation warning.
When both names exist, only the canonical view is read. The `comment` view has no deprecated `v*` alias.

![SQL-to-ARC Database Views Diagram](diagrams/SqlToArc_DatabaseViews.svg)

Presentation overview (PlantUML): [sql_to_arc_database_views.puml](sql_to_arc_database_views.puml)

The described views are based on the
[ARC ISA XLSX specification](https://github.com/nfdi4plants/ARC-specification/blob/release/ISA-XLSX.md) and are adapted
to match the features of ARCtrl. Currently we opt to make use of the greatest common divisor between the ISA XLSX
features and those offered by ARCtrl. An additional design objective of the views is not to introduce additional indices
and not to define complex relationships between the views. To achieve this goal some relationships are modeled in terms
of JSON strings instead of SQL construct. Creating JSON strings is possible in all popular SQL dialects and should
simplify view generation a lot.

SQL-to-ARC is designed to work with PostgreSQL, MySQL, MariaDB, MSSQL and OracleDB. Each DB defines its own set of
datatypes. But those we use in our views can be mapped to the same python types. The view definitions below make use of
PostgreSQL types. Refer to the following table to map the PostgreSQL types to other database engines.

| PostgreSQL type | MySQL/MariaDB type | MSSQL type | OracleDB type |
| --------------- | ------------------ | ---------- | ------------- |
| TEXT            | TEXT / VARCHAR     | NVARCHAR   | VARCHAR2      |
| INTEGER         | INT                | INT        | NUMBER        |
| TIMESTAMP       | TIMESTAMP          | DATETIME2  | TIMESTAMP     |

### View `investigation`

This view presents an investigation.

| Field               | Datatype | Required | Description                                                                                      |
| ------------------- | -------- | -------- | ------------------------------------------------------------------------------------------------ |
| identifier          | TEXT     | yes      | A database-unique identifier or an accession number provided by a repository.                    |
| title               | TEXT     | yes      | A concise name given to the investigation.                                                       |
| description_text    | TEXT     | yes      | A textual description of the investigation.                                                      |
| submission_date     | DATETIME | no       | The date on which the investigation was reported to the repository.                              |
| public_release_date | DATETIME | no       | The date on which the investigation was released publicly.                                       |
| licence             | TEXT     | no       | ARC package licence text (a URL or a short name such as `CC BY 4.0`). Leave `NULL` when unknown. |

Note: ISA XLSX omits investigation comments; ARCtrl / ARCitect expose them. Supply Comments via the `comment` view
(target_type `investigation`), not as columns on this view. OntologyAnnotation comments and top-level `ARC.Comments`
(alias of Investigation Comments after wrap) are out of scope for this contract.

Note: `licence` is the package licence of the ARC (RO-Crate `LICENSE` text), not a separate download licence for primary
data files. A blank or `NULL` value leaves ARCtrl’s default text `ALL RIGHTS RESERVED BY THE AUTHORS`. Leave `NULL` when
the licence is unknown.

### View `comment`

This optional view attaches ARCtrl name/value Comments to Investigation, Study, Assay, Person (contact), or Publication.
When the view is absent, SQL-to-ARC warns and proceeds with no view-supplied comments (config may still add
Investigation Comment `RDI URL`).

| Field             | Datatype | Required | Description                                                                                                                              |
| ----------------- | -------- | -------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| investigation_ref | TEXT     | yes      | The `investigation`.`identifier` this comment belongs to.                                                                                |
| target_type       | TEXT     | yes      | One of `investigation`, `study`, `assay`, `contact`, `publication`.                                                                      |
| target_ref        | TEXT     | no       | Target key (see below). `NULL` when `target_type` is `investigation` (or equal to `investigation_ref`).                                  |
| name              | TEXT     | yes      | Comment name (e.g. `subject [https://…]`).                                                                                               |
| value             | TEXT     | no       | Comment value/text.                                                                                                                      |
| row_index         | INTEGER  | no       | Optional stable order within a target: lower index first. When all indices for a target are `NULL`, encounter/stream order is preserved. |

**Target keys (`target_ref`):**

| target_type   | target_ref                                                                                  |
| ------------- | ------------------------------------------------------------------------------------------- |
| investigation | `NULL` or the investigation `identifier`                                                    |
| study / assay | that entity’s `identifier`                                                                  |
| publication   | first non-null of publication `doi`, `pubmed_id`, `title`                                   |
| contact       | contact `email` when present (case-insensitive); otherwise `last_name` + `/` + `first_name` |

Unmatched targets are skipped with a warning. When several contact or publication rows share the same match key (for
example the same email on investigation and study), the Comment is attached to each matched entity. Multiple Comments
may share the same `name` except the reserved Investigation name `RDI URL` (view wins over config when both are
present).

Person (contact) Comments are stored on the in-memory ARCtrl `Person.Comments` list. ARCtrl’s RO-Crate serialization
currently folds those into the Person’s `disambiguatingDescription` rather than emitting separate `@type: Comment` graph
nodes (Investigation/Study/Assay/Publication Comments do appear as Comment nodes).

### View `publication`

This view represents a publication for an investigation or study.

| Field             | Datatype | Required | Description                                                                                                                                              |
| ----------------- | -------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| pubmed_id         | TEXT     | no       | The [PubMed IDs](https://pubmed.ncbi.nlm.nih.gov/) of the described publication(s) associated with this investigation.                                   |
| doi               | TEXT     | no       | A [Digital Object Identifier (DOI)](https://www.doi.org/) for that publication (where available).                                                        |
| authors           | TEXT     | no       | The list of authors associated with that publication.                                                                                                    |
| title             | TEXT     | no       | The title of publication associated with the investigation.                                                                                              |
| status_term       | TEXT     | no       | A string representation for an ontology reference to a publication status (e.g. 'draft', 'in review', ...).                                              |
| status_uri        | TEXT     | no       | An URI of an ontology reference to a publication status.                                                                                                 |
| status_version    | TEXT     | no       | The version of the ontology the publication status refers to.                                                                                            |
| target_type       | TEXT     | yes      | Either `investigation`, `study`.                                                                                                                         |
| target_ref        | TEXT     | no       | The `study`.`identifier` that identifies the study this publication belongs to. NULL, if it does not belong to a study, but to the investigation itself. |
| investigation_ref | TEXT     | yes      | The `investigation`.`identifier` this publication belongs to. This is always required, even it's a study.                                                |

Note: publication Comments are supplied via the `comment` view (`target_type` `publication`), not as columns here.

### View `contact`

This view represents a person or contact that is involved in creating an investigation, a study or an assay.

| Field             | Datatype | Required | Description                                                                                                                                                                                                                                                                                                                                                                         |
| ----------------- | -------- | -------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| last_name         | TEXT     | no       | The last name of a person associated with the investigation.                                                                                                                                                                                                                                                                                                                        |
| first_name        | TEXT     | no       | Investigation Person Name.                                                                                                                                                                                                                                                                                                                                                          |
| mid_initials      | TEXT     | no       | The middle initials of a person associated with the investigation.                                                                                                                                                                                                                                                                                                                  |
| email             | TEXT     | no       | The email address of a person associated with the investigation.                                                                                                                                                                                                                                                                                                                    |
| phone             | TEXT     | no       | The telephone number of a person associated with the investigation.                                                                                                                                                                                                                                                                                                                 |
| fax               | TEXT     | no       | The fax number of a person associated with the investigation.                                                                                                                                                                                                                                                                                                                       |
| postal_address    | TEXT     | no       | The address of a person associated with the investigation.                                                                                                                                                                                                                                                                                                                          |
| affiliation       | TEXT     | no       | The organization affiliation for a person associated with the investigation.                                                                                                                                                                                                                                                                                                        |
| orcid             | TEXT     | no       | ORCID iD of the person when the source can supply it. Leave `NULL` when unknown.                                                                                                                                                                                                                                                                                                    |
| roles             | TEXT     | no       | A JSON string (list of dicts) defining the roles of a contact. Each contact can have an arbitrary number of roles, comprising the outer list of the JSON string. Each role definition is an ontology reference that consists of a readable string, a URI and a version, modeled as inner dict in the JSON string: [{"term": "...", "uri": "https://...", "version": "..."}, {...}]. |
| target_type       | TEXT     | yes      | Either `investigation`, `study` or `assay`.                                                                                                                                                                                                                                                                                                                                         |
| target_ref        | TEXT     | no       | The `study`.`identifier` or `assay`.`identifier` denoting the target this contact belongs to. NULL in case the target is the investigation.                                                                                                                                                                                                                                         |
| investigation_ref | TEXT     | yes      | The `investigation`.`identifier` the contact belongs to. This is always required, even it's a study or assay contact.                                                                                                                                                                                                                                                               |

Note: leave `orcid` `NULL` when the identifier is unknown. Do not invent an ORCID. A non-empty value is exported on the
ARC person. Contact Comments are supplied via the `comment` view (`target_type` `contact`), not as columns here.

### View `study`

This view represents a study as part of an investigation.

| Field               | Datatype | Required | Description                                                                                                                                                                                                 |
| ------------------- | -------- | -------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| identifier          | TEXT     | yes      | An ARC-unique identifier, either a temporary identifier supplied by users or one generated by a repository or other database. For example, it could be an identifier complying with the LSID specification. |
| title               | TEXT     | yes      | A mandatory concise phrase used to encapsulate the purpose and goal of the study.                                                                                                                           |
| description_text    | TEXT     | no       | A textual description of the study, with components such as objective or goals.                                                                                                                             |
| submission_date     | DATETIME | no       | The date on which the study is submitted to an archive.                                                                                                                                                     |
| public_release_date | DATETIME | no       | The date on which the study SHOULD be released publicly.                                                                                                                                                    |
| investigation_ref   | TEXT     | yes      | The `investigation`.`identifier` that identifies the investigation this study belongs to (corresponds to a foreign key constraint).                                                                         |

Note: study Comments are supplied via the `comment` view (`target_type` `study`), not as columns here.

### View `assay`

This view represents an assay as part of an investigation.

Note: in the ISA world an assay is part of a study. Inside an ARC an assay may exist without a study or be assigned to
several studies -- although there is no direct reference from an assay to a study, so it's unclear how the assay-study
relationship is established.

| Field                    | Datatype | Required | Description                                                                                                                                                                                                 |
| ------------------------ | -------- | -------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| identifier               | TEXT     | yes      | An ARC-unique identifier, either a temporary identifier supplied by users or one generated by a repository or other database. For example, it could be an identifier complying with the LSID specification. |
| title                    | TEXT     | no       | A concise phrase used to encapsulate the purpose and goal of the assay.                                                                                                                                     |
| description_text         | TEXT     | no       | A textual description of the assay, with components such as objective or goals.                                                                                                                             |
| measurement_type_term    | TEXT     | no       | A string representation for an ontology reference to a measurement type.                                                                                                                                    |
| measurement_type_uri     | TEXT     | no       | An URI of an ontology reference to a measurement type.                                                                                                                                                      |
| measurement_type_version | TEXT     | no       | The version of the ontology the measurement type refers to.                                                                                                                                                 |
| technology_type_term     | TEXT     | no       | A string representation for an ontology reference to a technology type.                                                                                                                                     |
| technology_type_uri      | TEXT     | no       | An URI of an ontology reference to a technology type.                                                                                                                                                       |
| technology_type_version  | TEXT     | no       | The version of the ontology the technology type refers to.                                                                                                                                                  |
| technology_platform      | TEXT     | no       | Manufacturer and platform name, e.g. Bruker AVANCE.                                                                                                                                                         |
| investigation_ref        | TEXT     | yes      | The `investigation`.`identifier` that identifies the investigation this assay belongs to (corresponds to a foreign key constraint).                                                                         |
| study_ref                | TEXT     | no       | A JSON array string of `study`.`identifier` values for every study this assay is registered in. One assay identifier is one row; do not repeat the row per study.                                           |

Note: assay Comments are supplied via the `comment` view (`target_type` `assay`), not as columns here. Also the ISA XLSX
spec defines the `technology_platform` as a string, while it can be an ontology annotation in `ARCtrl` and `ARCitect`.

In addition to the entity `Assay` there is the identical entity `StudyAssay` defined in the ISA XLSX spec. We're not
sure if this intended or a bug.

### View `annotation_table`

This view in fact represents an annotation table cell (refer to the ARCitect table for a graphical representation). In
addition it also contains all information about the annotation table column the cell belongs to and the annotation table
the column belongs to. In pure SQL we would distribute this information among the three entities AnnotationTable,
AnnotationTableColumn (referencing the annotation table) and AnnotationTableCell (referencing the
AnnotationTableColumn). This requires dedicated indices of AnnotationTable and AnnotationTableColumn, but we do not want
to introduce additional index columns in the views. Interestingly, without an additional index column, all columns of an
AnnotationTable are required to reference it unambiguously, the same holds true for AnnotationTableColumns. So when we
define an AnnotationTableCell, we need to specify all information included in the corresponding AnnotationTableColumn
and AnnotationTable. Thus we can just omit AnnotationTableColumn and AnnotationTable and rename AnnotationTableCell to
`annotation_table`.

An important feature of an annotation table column is its type. Please refer to
<https://nfdi4plants.github.io/AnnotationPrinciples/> for some documentation on the type.

An annotation table cell may have a value or an ontology reference or both. Probably most cells will just use an
ontology reference to denote some feature or characteristic. If no ontology reference is suitable, it is possible to
define a free-text cell by specifying the value field instead. If both the value and the ontology reference are
specified, we refer to this as a unit cell. The value should then be numerical (aka convertable to a number) and the
ontology reference is considered to refer to a physical unit term.

| Field                     | Datatype | Required | Description                                                                                                                                                                                                                                                         |
| ------------------------- | -------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| table_name                | TEXT     | yes      | The name for the annotation table (as shown in the ARCitect bottom tabs).                                                                                                                                                                                           |
| target_type               | TEXT     | yes      | Either `study` or `assay`, depending on the entity type, this annotation table belongs to.                                                                                                                                                                          |
| target_ref                | TEXT     | yes      | The `study`.`identifier` or `assay`.`identifier`, depending on `target_type`.                                                                                                                                                                                       |
| investigation_ref         | TEXT     | yes      | The `investigation`.`identifier` this annotation table belongs to.                                                                                                                                                                                                  |
| column_type               | TEXT     | yes      | The annotation table column type. Allowed values are: `characteristic`, `comment`, `component`, `date`, `factor`, `input`, `output`, `parameter`, `performer`.                                                                                                      |
| column_io_type            | TEXT     | no       | In case the annotation table column type is `input` or `output` the field `column_io_type` is required. Allowed values for `column_io_type` are: `data`, `material_name`, `sample_name` or `source_name` (the latter is only valid, if the column type is `input`). |
| column_value              | TEXT     | no       | In case the annotation table column type is `comment` the `column_value` field is required.                                                                                                                                                                         |
| column_annotation_term    | TEXT     | no       | String representation for an ontology reference that is needed depending on the annotation table column type. Required for the column types: `characteristic`, `component`, `factor` and `parameter`.                                                               |
| column_annotation_uri     | TEXT     | no       | URI for the annotation table column ontology reference.                                                                                                                                                                                                             |
| column_annotation_version | TEXT     | no       | Version of the ontology of the column annotation.                                                                                                                                                                                                                   |
| row_index                 | INTEGER  | yes      | The row of the annotation table the cell belongs to.                                                                                                                                                                                                                |
| cell_value                | TEXT     | no       | The value of the annotation table cell.                                                                                                                                                                                                                             |
| cell_annotation_term      | TEXT     | no       | String representation for an ontology reference for an annotation table cell.                                                                                                                                                                                       |
| cell_annotation_uri       | TEXT     | no       | URI for the ontology reference for an annotation table cell.                                                                                                                                                                                                        |
| cell_annotation_version   | TEXT     | no       | Version of the ontology of the annotation of a table cell.                                                                                                                                                                                                          |

Note: `ARCtrl` allows the definition of `input` or `output` columns without a `column_io_type` but with a `column_value`
instead. As this is not covered by the ISA XLSX spec, we omit this feature here. Actually there are further
`column_type`'s available: `protocol_description`, `protocol_ref`, `protocol_type` and `protocol_uri`. But as `ARCtrl`
has no dedicated notion of a protocols -- outside of annotation tables -- we neglect them here.
