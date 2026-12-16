# Proposal

## Why

ARCtrl exposes `Comment` name/value lists on Investigation, Study, Assay, Person, and Publication, but the SQL view
contract omits them (ISA-XLSX compatibility note). Downstream PMS work (subjects as `subject [<URI>]` Comments, API
fallback) needs mappers to emit real Comments when the source has them. sql-to-arc already writes a synthetic
investigation Comment (`RDI URL`) and must keep doing so. A JSON array on each entity would fight the original view
design (JSON only as a last resort); Comments are naturally 1–n rows, like `contact` / `publication`.

## What Changes

- Add a sixth entity view `comment` (canonical name; no deprecated `v*` alias required for this new view) with
  `investigation_ref`, `target_type`, `target_ref`, `name`, `value`, and optional `row_index` for stable order.
- Stream comments by investigation batch (same pattern as contacts/publications) and attach them to the matching
  Investigation / Study / Assay / Person / Publication `.Comments` lists.
- Keep appending the synthetic investigation Comment `RDI URL` from config when set; skip appending if a view comment
  with that name already exists (view wins).
- Update `docs/sql_to_arc_database_views.md`, empty-view SQL, demo fixtures, PlantUML as needed, and unit tests (present
  / absent / order / RDI URL dedupe).
- Document that top-level `ARC.Comments` is the same list as Investigation after `from_arc_investigation`, and that
  `OntologyAnnotation.Comments` are out of scope (not serialized to RO-Crate today).

## Capabilities

### New Capabilities

- (none)

### Modified Capabilities

- `database-access`: New `comment` view; row model; stream with related data.
- `arc-building`: Attach streamed comments to the five ARCtrl entities; preserve `RDI URL` behaviour.

## Impact

- View contract / RDI views, models, database streaming, builder, docs, demo/empty SQL, unit tests.
- RDIs that omit the view stay compatible (missing optional view → warning + empty stream, existing behaviour).
- Enables later subject Comments (#419) as rows with `name` = `subject [<URI>]`.

## Non-goals

- JSON `comments` columns on the five entity views
- `OntologyAnnotation.Comments` on header/cell terms
- Separate modelling of top-level `ARC.Comments`
- Views for `ArcRun` / `ArcWorkflow` / `Data`
- API-side default subject injection (middleware API #769)
