"""ARC object building logic for the SQL-to-ARC conversion process."""

from __future__ import annotations

import gc
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import cast

from arctrl import (
    ARC,
    ArcAssay,
    ArcStudy,
    ArcTable,
    Comment,
    CompositeCell,
    CompositeHeader,
    IOType,
    Person,
    Publication,
)
from arctrl.py.Core.Table.composite_cell import Data

from middleware.shared.json_types import JsonValue
from middleware.sql_to_arc.context import ArcBuildData
from middleware.sql_to_arc.mapper import (
    map_assay,
    map_contact,
    map_investigation,
    map_publication,
    map_study,
)
from middleware.sql_to_arc.models import (
    AnnotationTableRow,
    AssayRow,
    CommentRow,
    ContactRow,
    PublicationRow,
    StudyRow,
)
from middleware.sql_to_arc.ontology import OntologySourceRegistry, make_ontology_annotation


@dataclass(frozen=True, slots=True)
class BuildWarning:
    """Non-fatal accommodation recorded during a successful ARC build."""

    message: str
    kind: str


@dataclass(frozen=True, slots=True)
class ArcBuildResult:
    """Worker IPC payload: ARC JSON string plus structured build warnings."""

    arc_json: str
    warnings: tuple[BuildWarning, ...] = ()


@dataclass
class _BuildContext:
    """Shared study/assay maps and ontology registry for one ARC assemble."""

    study_map: dict[str, ArcStudy]
    assay_map: dict[str, ArcAssay]
    registry: OntologySourceRegistry
    warnings: list[BuildWarning]
    contacts_by_key: dict[str, list[Person]] = field(default_factory=dict)
    publications_by_key: dict[str, list[Publication]] = field(default_factory=dict)


logger = logging.getLogger(__name__)

# Fields ignored when comparing duplicate assay rows (same identifier).
_ASSAY_ROW_COMPARE_EXCLUDE = {"identifier", "investigation_ref", "study_ref_plain_coerced"}

# Fields ignored when comparing duplicate vStudy rows (same identifier).
_STUDY_ROW_COMPARE_EXCLUDE = {"identifier", "investigation_ref"}


class DuplicateAssayRowError(ValueError):
    """Duplicate assay identifier with conflicting metadata (not just study_ref)."""

    def __init__(self, assay_id: str, fields: list[str]) -> None:
        """Initialize with the duplicate assay id and conflicting field names."""
        self.assay_id = assay_id
        self.fields = fields
        field_list = ", ".join(fields)
        super().__init__(f'Duplicate assay identifier "{assay_id}" with conflicting fields: {field_list}')

    def __reduce__(self) -> tuple[type[DuplicateAssayRowError], tuple[str, list[str]]]:
        """Preserve assay_id and fields when the exception crosses a process pool boundary."""
        return (self.__class__, (self.assay_id, self.fields))


class DuplicateStudyRowError(ValueError):
    """Duplicate study identifier with conflicting metadata."""

    def __init__(self, study_id: str, fields: list[str]) -> None:
        """Initialize with the duplicate study id and conflicting field names."""
        self.study_id = study_id
        self.fields = fields
        field_list = ", ".join(fields)
        super().__init__(f'Duplicate study identifier "{study_id}" with conflicting fields: {field_list}')

    def __reduce__(self) -> tuple[type[DuplicateStudyRowError], tuple[str, list[str]]]:
        """Preserve study_id and fields when the exception crosses a process pool boundary."""
        return (self.__class__, (self.study_id, self.fields))


def _conflicting_assay_fields(first: AssayRow, second: AssayRow) -> list[str]:
    """Return field names that differ between two rows excluding link-only columns."""
    first_payload = first.model_dump(exclude=_ASSAY_ROW_COMPARE_EXCLUDE)
    second_payload = second.model_dump(exclude=_ASSAY_ROW_COMPARE_EXCLUDE)
    return sorted(
        key for key in first_payload.keys() | second_payload.keys() if first_payload.get(key) != second_payload.get(key)
    )


def _conflicting_study_fields(first: StudyRow, second: StudyRow) -> list[str]:
    """Return field names that differ between two study rows excluding link-only columns."""
    first_payload = first.model_dump(exclude=_STUDY_ROW_COMPARE_EXCLUDE)
    second_payload = second.model_dump(exclude=_STUDY_ROW_COMPARE_EXCLUDE)
    return sorted(
        key for key in first_payload.keys() | second_payload.keys() if first_payload.get(key) != second_payload.get(key)
    )


def _add_studies_to_arc(arc: ARC, investigation_id: str, study_rows: list[StudyRow]) -> dict[str, ArcStudy]:
    """Add studies to ARC (deduped by identifier) and return study map."""
    study_map: dict[str, ArcStudy] = {}
    study_row_by_id: dict[str, StudyRow] = {}
    duplicate_row_skip_count = 0
    for s_row in study_rows:
        study_id = str(s_row.identifier)
        if study_id in study_map:
            conflicting = _conflicting_study_fields(study_row_by_id[study_id], s_row)
            if conflicting:
                raise DuplicateStudyRowError(study_id, conflicting)
            duplicate_row_skip_count += 1
            continue
        study = map_study(s_row)
        arc.AddRegisteredStudy(study)
        study_map[study_id] = study
        study_row_by_id[study_id] = s_row
    if duplicate_row_skip_count:
        logger.warning(
            'Investigation "%s": skipped %d duplicate vStudy row(s) with the same study identifier '
            "(ARCtrl requires unique study identifiers).",
            investigation_id,
            duplicate_row_skip_count,
        )
    return study_map


def _log_nonspec_contact_warnings(
    investigation_id: str,
    *,
    native_roles_count: int,
    missing_given_name_count: int,
    warnings: list[BuildWarning],
) -> None:
    """Emit aggregated warnings per investigation for non-spec contact shapes."""
    if native_roles_count:
        message = (
            f'Investigation "{investigation_id}": {native_roles_count} contact(s) use native JSON roles '
            "(list) instead of a JSON string per SQL-to-ARC view spec; coerced automatically "
            "(common in some RDI exports)."
        )
        logger.warning("%s", message)
        warnings.append(BuildWarning(message=message, kind="contact_native_roles"))
    if missing_given_name_count:
        message = (
            f'Investigation "{investigation_id}": {missing_given_name_count} contact(s) have no '
            "first_name in vContact; using an empty given name for ARCtrl serialization "
            "(common in some RDI exports)."
        )
        logger.warning("%s", message)
        warnings.append(BuildWarning(message=message, kind="contact_missing_given_name"))


def _log_nonspec_study_ref_warnings(
    investigation_id: str,
    *,
    plain_study_ref_count: int,
    warnings: list[BuildWarning],
) -> None:
    """Emit one warning per investigation when study_ref is a plain study id."""
    if plain_study_ref_count:
        message = (
            f'Investigation "{investigation_id}": {plain_study_ref_count} assay(s) use plain-text '
            "study_ref (single study ID) instead of a JSON array per SQL-to-ARC view spec; "
            "coerced automatically (common in some RDI exports)."
        )
        logger.warning("%s", message)
        warnings.append(BuildWarning(message=message, kind="plain_study_ref"))


def _add_assays_to_arc(
    arc: ARC,
    investigation_id: str,
    assay_rows: list[AssayRow],
    study_map: dict[str, ArcStudy],
    registry: OntologySourceRegistry,
) -> tuple[dict[str, ArcAssay], list[BuildWarning]]:
    """Add assays to ARC, link to studies, and return assay map plus accommodation warnings."""
    assay_map: dict[str, ArcAssay] = {}
    assay_row_by_id: dict[str, AssayRow] = {}
    warnings: list[BuildWarning] = []
    if assay_rows and not study_map:
        logger.warning(
            "Investigation has %d assay(s) but no studies — assays will not be linked to any study.",
            len(assay_rows),
        )
    for a_row in assay_rows:
        assay_id = str(a_row.identifier)
        if assay_id in assay_map:
            conflicting = _conflicting_assay_fields(assay_row_by_id[assay_id], a_row)
            if not conflicting:
                conflicting = ["duplicate row"]
            raise DuplicateAssayRowError(assay_id, conflicting)

        assay = map_assay(a_row, registry)
        arc.AddAssay(assay)
        assay_map[assay_id] = assay
        assay_row_by_id[assay_id] = a_row
        _link_assay_to_studies(assay, a_row.study_ref, study_map)

    plain_study_ref_count = sum(1 for row in assay_rows if row.study_ref_plain_coerced)
    _log_nonspec_study_ref_warnings(
        investigation_id,
        plain_study_ref_count=plain_study_ref_count,
        warnings=warnings,
    )

    return assay_map, warnings


type AnnotationColumnKey = tuple[
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
]
type AnnotationTableKey = tuple[str | None, str | None, str | None]


def _link_assay_to_studies(
    assay: ArcAssay,
    study_ref_val: JsonValue,
    study_map: dict[str, ArcStudy],
) -> None:
    """Link an assay to one or more studies based on the study_ref value."""
    if not study_ref_val:
        return

    study_refs: list[JsonValue]
    if isinstance(study_ref_val, list):
        study_refs = study_ref_val
    elif isinstance(study_ref_val, str):
        try:
            parsed = json.loads(study_ref_val)
            study_refs = parsed if isinstance(parsed, list) else [study_ref_val]
        except json.JSONDecodeError:
            study_refs = [study_ref_val]
    else:
        study_refs = [study_ref_val]

    for s_ref in study_refs:
        s_key = str(s_ref)
        if s_key in study_map:
            study_map[s_key].RegisterAssay(assay.Identifier)


def _contact_match_key(row: ContactRow) -> str | None:
    """Stable key used by comment.target_ref for contact targets.

    Email keys are case-folded so ``target_ref`` matching is case-insensitive.
    """
    if row.email and str(row.email).strip():
        return str(row.email).strip().casefold()
    last = (row.last_name or "").strip()
    first = (row.first_name or "").strip()
    if last or first:
        return f"{last}/{first}"
    return None


def _publication_match_key(row: PublicationRow) -> str | None:
    """Stable key used by comment.target_ref for publication targets."""
    for val in (row.doi, row.pubmed_id, row.title):
        if val is not None and str(val).strip():
            return str(val).strip()
    return None


def _register_contact(ctx: _BuildContext, row: ContactRow, person: Person) -> None:
    """Index a mapped person for comment attachment."""
    key = _contact_match_key(row)
    if key is not None:
        ctx.contacts_by_key.setdefault(key, []).append(person)


def _register_publication(ctx: _BuildContext, row: PublicationRow, publication: Publication) -> None:
    """Index a mapped publication for comment attachment."""
    key = _publication_match_key(row)
    if key is not None:
        ctx.publications_by_key.setdefault(key, []).append(publication)


def _add_contacts_to_arc(
    arc: ARC,
    inv_id: str,
    contacts: list[ContactRow],
    ctx: _BuildContext,
) -> None:
    """Add contacts to investigation, studies, and assays."""
    # Investigation contacts
    inv_contacts = [
        c for c in contacts if str(c.investigation_ref) == inv_id and getattr(c, "target_type", None) == "investigation"
    ]
    for c_row in inv_contacts:
        person = map_contact(c_row, ctx.registry)
        arc.Contacts.append(person)
        _register_contact(ctx, c_row, person)

    # Study contacts
    for s_id, study in ctx.study_map.items():
        stu_contacts = [
            c
            for c in contacts
            if str(c.investigation_ref) == inv_id
            and getattr(c, "target_type", None) == "study"
            and str(getattr(c, "target_ref", None)) == s_id
        ]
        for c_row in stu_contacts:
            person = map_contact(c_row, ctx.registry)
            study.Contacts.append(person)
            _register_contact(ctx, c_row, person)

    # Assay contacts
    for a_id, assay in ctx.assay_map.items():
        ass_contacts = [
            c
            for c in contacts
            if str(c.investigation_ref) == inv_id
            and getattr(c, "target_type", None) == "assay"
            and str(getattr(c, "target_ref", None)) == a_id
        ]
        for c_row in ass_contacts:
            person = map_contact(c_row, ctx.registry)
            assay.Performers.append(person)
            _register_contact(ctx, c_row, person)

    inv_contacts_for_warnings = [c for c in contacts if str(c.investigation_ref) == inv_id]
    _log_nonspec_contact_warnings(
        inv_id,
        native_roles_count=sum(1 for c in inv_contacts_for_warnings if c.roles_native_json_coerced),
        missing_given_name_count=sum(1 for c in inv_contacts_for_warnings if c.given_name_missing_coerced),
        warnings=ctx.warnings,
    )


def _add_publications_to_arc(
    arc: ARC,
    inv_id: str,
    publications: list[PublicationRow],
    ctx: _BuildContext,
) -> None:
    """Add publications to investigation and studies."""
    # Investigation publications
    inv_pubs = [
        p
        for p in publications
        if str(p.investigation_ref) == inv_id and getattr(p, "target_type", None) == "investigation"
    ]
    for p_row in inv_pubs:
        publication = map_publication(p_row, ctx.registry)
        arc.Publications.append(publication)
        _register_publication(ctx, p_row, publication)

    # Study publications
    for s_id, study in ctx.study_map.items():
        stu_pubs = [
            p
            for p in publications
            if str(p.investigation_ref) == inv_id
            and getattr(p, "target_type", None) == "study"
            and str(getattr(p, "target_ref", None)) == s_id
        ]
        for p_row in stu_pubs:
            publication = map_publication(p_row, ctx.registry)
            study.Publications.append(publication)
            _register_publication(ctx, p_row, publication)


# Maps DB schema column_io_type values (snake_case DB contract) to the canonical
# strings recognised by IOType.of_string() (ARCitect display names).
_IO_TYPE_MAP: dict[str, str] = {
    "source_name": "Source Name",
    "sample_name": "Sample Name",
    "data": "Data",
    "material_name": "Material",
}


def _get_column_key(r: AnnotationTableRow) -> AnnotationColumnKey:
    """Extract a unique key for a column definition."""
    return (
        r.column_type,
        r.column_io_type,
        r.column_value,
        r.column_annotation_term,
        r.column_annotation_uri,
        r.column_annotation_version,
        r.column_name,  # Fallback for simple tests
    )


def _build_header(
    key: AnnotationColumnKey,
    registry: OntologySourceRegistry | None = None,
) -> CompositeHeader | None:
    """Build a CompositeHeader from a column key tuple."""
    c_type, c_io, c_val, c_ann_term, c_ann_uri, c_ann_ver, c_name = key
    try:
        oa = make_ontology_annotation(c_ann_term, c_ann_uri, c_ann_ver, registry)

        if c_type in {"input", "output"} and not c_io:
            default_io = "Source Name" if c_type == "input" else "Sample Name"
            logger.warning(
                "column_io_type missing for column_type '%s'; defaulting to '%s'",
                c_type,
                default_io,
            )

        # Dispatch table for different header types
        handlers = {
            "input": lambda: CompositeHeader.input(
                IOType.of_string(_IO_TYPE_MAP.get(c_io or "", c_io or "Source Name"))
            ),
            "output": lambda: CompositeHeader.output(
                IOType.of_string(_IO_TYPE_MAP.get(c_io or "", c_io or "Sample Name"))
            ),
            "characteristic": lambda: CompositeHeader.characteristic(oa),
            "factor": lambda: CompositeHeader.factor(oa),
            "parameter": lambda: CompositeHeader.parameter(oa),
            "component": lambda: CompositeHeader.component(oa),
            "comment": lambda: CompositeHeader.comment(c_val or ""),
            "performer": CompositeHeader.performer,
            "date": CompositeHeader.date,
        }

        if c_type in handlers:
            return handlers[c_type]()
        if c_name:
            # Fallback for simple/untyped headers
            return CompositeHeader.OfHeaderString(c_name)

    except (ValueError, TypeError, AttributeError) as e:
        logger.warning("Failed to create header for type %s: %s", c_type, e)
    return None


def _empty_cell_for_header(header: CompositeHeader) -> CompositeCell:
    """Return an empty cell that validates against *header*.

    Term columns (Parameter / Characteristic / Factor / …) reject ``free_text("")``
    next to unitized or term cells (ARCtrl ``ValidateAgainstHeader``). Use
    ``CompositeCell.empty_term`` there; data columns keep an empty Data cell;
    free-text IO columns keep ``free_text("")``.
    """
    if header.IsDataColumn:
        return CompositeCell.data(Data())
    if header.IsTermColumn:
        return CompositeCell.empty_term
    return CompositeCell.free_text("")


def _build_single_cell(
    cell_row: AnnotationTableRow,
    header: CompositeHeader,
    registry: OntologySourceRegistry | None = None,
) -> CompositeCell:
    """Build a single CompositeCell from a database row."""
    cv = cell_row.cell_value
    cat = cell_row.cell_annotation_term
    cau = cell_row.cell_annotation_uri
    cav = cell_row.cell_annotation_version

    # Unitized cell (value + ontology term)
    if cv is not None and cat is not None:
        return CompositeCell.unitized(str(cv), make_ontology_annotation(cat, cau, cav, registry))

    # Term cell (ontology term only)
    if cat is not None:
        return CompositeCell.term(make_ontology_annotation(cat, cau, cav, registry))

    # Data cell (file path) — required when header is a Data-type IO column
    if header.IsDataColumn:
        return CompositeCell.data(Data(name=str(cv)) if cv is not None else Data())

    # Text value? (either from new schema 'cell_value' or fallback 'value')
    val_to_use = cv
    if val_to_use is not None:
        if header.IsTermColumn:
            # If the column expects a term, wrap the text in an annotation
            return CompositeCell.term(make_ontology_annotation(str(val_to_use), None, None, registry))
        return CompositeCell.free_text(str(val_to_use))

    return _empty_cell_for_header(header)


def _build_column_cells(
    rows_map: dict[int, AnnotationTableRow],
    max_row_idx: int,
    header: CompositeHeader,
    registry: OntologySourceRegistry,
) -> list[CompositeCell]:
    """Build a list of CompositeCell objects for a column."""
    col_cells = []
    for idx in range(max_row_idx + 1):
        cell_row = rows_map.get(idx)
        if not cell_row:
            col_cells.append(_empty_cell_for_header(header))
        else:
            col_cells.append(_build_single_cell(cell_row, header, registry))
    return col_cells


def _build_arc_table(
    t_name: str,
    rows: list[AnnotationTableRow],
    registry: OntologySourceRegistry,
) -> ArcTable | None:
    """Build an ArcTable from flat database rows."""
    if not rows:
        return None

    table = ArcTable.init(t_name)

    # Determine max row index
    max_row_idx = max((r.row_index for r in rows), default=-1)
    if max_row_idx < 0:
        return None

    col_keys: list[AnnotationColumnKey] = []
    seen_keys: set[AnnotationColumnKey] = set()
    col_to_rows: dict[AnnotationColumnKey, dict[int, AnnotationTableRow]] = defaultdict(dict)

    for r in rows:
        key = _get_column_key(r)
        if key not in seen_keys:
            col_keys.append(key)
            seen_keys.add(key)
        col_to_rows[key][r.row_index] = r

    for key in col_keys:
        header = _build_header(key, registry)
        if not header:
            continue

        # Build Cells for this column
        col_cells = _build_column_cells(col_to_rows[key], max_row_idx, header, registry)
        table.AddColumn(header, col_cells)

    return table


def _process_annotation_tables(
    inv_id: str,
    annotations: list[AnnotationTableRow],
    ctx: _BuildContext,
) -> None:
    """Process and add annotation tables."""
    tables_groups: dict[AnnotationTableKey, list[AnnotationTableRow]] = defaultdict(list)
    for ann in annotations:
        if ann.investigation_ref == inv_id:
            key = (ann.target_type, ann.target_ref, ann.table_name)
            tables_groups[key].append(ann)

    for (t_type, t_ref, t_name), rows in tables_groups.items():
        if not t_name:
            continue

        target = None
        if t_type == "study" and isinstance(t_ref, str):
            target = ctx.study_map.get(t_ref)
        elif t_type == "assay" and isinstance(t_ref, str):
            target = ctx.assay_map.get(t_ref)

        if target:
            table = _build_arc_table(t_name, rows, ctx.registry)
            if table:
                target.AddTable(table)
        else:
            logger.warning(
                "Annotation table '%s' targets %s '%s' which does not exist in this investigation; skipping.",
                t_name,
                t_type,
                t_ref,
            )


def _sort_comments_for_target(rows: list[CommentRow]) -> list[CommentRow]:
    """Order comments by row_index ascending (nulls last), else encounter order."""
    indexed = list(enumerate(rows))
    indexed.sort(
        key=lambda item: (
            item[1].row_index is None,
            item[1].row_index if item[1].row_index is not None else 0,
            item[0],
        )
    )
    return [row for _, row in indexed]


def _warn_skip_comment(row: CommentRow, reason: str, *args: object) -> None:
    """Log a skip warning for an unmatched or invalid comment target."""
    logger.warning('Comment "%s" ' + reason + "; skipping.", row.name, *args)


def _resolve_investigation_comments(row: CommentRow, inv_id: str, arc: ARC) -> list[Comment] | None:
    """Resolve investigation-targeted comments."""
    target_ref = row.target_ref
    if target_ref is not None and str(target_ref).strip() and str(target_ref).strip() != inv_id:
        _warn_skip_comment(row, 'targets investigation "%s" which does not match "%s"', target_ref, inv_id)
        return None
    return cast(list[Comment], arc.Comments)


def _resolve_keyed_entity_comments(
    row: CommentRow,
    entity_label: str,
    entity_map: dict[str, ArcStudy] | dict[str, ArcAssay],
) -> list[Comment] | None:
    """Resolve study/assay comments by identifier."""
    target_ref = row.target_ref
    entity = entity_map.get(str(target_ref)) if target_ref is not None else None
    if entity is None:
        _warn_skip_comment(row, 'targets %s "%s" which does not exist', entity_label, target_ref)
        return None
    return cast(list[Comment], entity.Comments)


def _resolve_indexed_comments(
    row: CommentRow,
    entity_label: str,
    index: dict[str, list[Person]] | dict[str, list[Publication]],
    *,
    casefold_key: bool = False,
) -> list[list[Comment]] | None:
    """Resolve contact/publication comments by match key.

    Zero matches → skip. One or more matches → attach to every matched entity (the same
    person/paper listed on investigation and study is a common RDI shape, not ambiguity).
    """
    key = str(row.target_ref).strip() if row.target_ref is not None else ""
    if casefold_key:
        key = key.casefold()
    matches = index.get(key, []) if key else []
    if not matches:
        _warn_skip_comment(row, 'targets %s "%s" with 0 match(es)', entity_label, row.target_ref)
        return None
    return [cast(list[Comment], match.Comments) for match in matches]


def _resolve_comment_targets(
    row: CommentRow,
    inv_id: str,
    arc: ARC,
    ctx: _BuildContext,
) -> list[list[Comment]] | None:
    """Return Comments lists for a comment row, or None when the target is skipped."""
    single = {
        "investigation": lambda: _resolve_investigation_comments(row, inv_id, arc),
        "study": lambda: _resolve_keyed_entity_comments(row, "study", ctx.study_map),
        "assay": lambda: _resolve_keyed_entity_comments(row, "assay", ctx.assay_map),
    }
    if row.target_type in single:
        resolved = single[row.target_type]()
        return None if resolved is None else [resolved]
    if row.target_type == "contact":
        return _resolve_indexed_comments(row, "contact", ctx.contacts_by_key, casefold_key=True)
    if row.target_type == "publication":
        return _resolve_indexed_comments(row, "publication", ctx.publications_by_key)
    _warn_skip_comment(row, 'has unknown target_type "%s"', row.target_type)
    return None


def _comment_group_key(row: CommentRow, inv_id: str) -> tuple[str, str | None]:
    """Group key so equivalent investigation ``target_ref`` forms share one sort bucket."""
    if row.target_type == "investigation":
        target_ref = row.target_ref
        if target_ref is None or not str(target_ref).strip() or str(target_ref).strip() == inv_id:
            return ("investigation", None)
        return ("investigation", str(target_ref).strip())
    return (row.target_type, row.target_ref)


def _attach_comments(
    arc: ARC,
    inv_id: str,
    comments: list[CommentRow],
    ctx: _BuildContext,
) -> None:
    """Attach streamed comment rows to targeted entity Comments lists."""
    relevant = [c for c in comments if str(c.investigation_ref) == inv_id]
    groups: dict[tuple[str, str | None], list[CommentRow]] = defaultdict(list)
    for comment_row in relevant:
        groups[_comment_group_key(comment_row, inv_id)].append(comment_row)

    for rows in groups.values():
        ordered = _sort_comments_for_target(rows)
        # Resolve once per group using the first row (same normalized target).
        target_lists = _resolve_comment_targets(ordered[0], inv_id, arc, ctx)
        if target_lists is None:
            continue
        for comment_row in ordered:
            for target_comments in target_lists:
                target_comments.append(Comment(name=comment_row.name, value=comment_row.value or ""))


def _apply_rdi_provenance_comments(arc: ARC, rdi_url: str | None) -> None:
    """Attach non-empty RDI URL as an investigation Comment; view Comments win on name clash."""
    if not rdi_url or not rdi_url.strip():
        return
    if any(getattr(c, "Name", None) == "RDI URL" for c in arc.Comments):
        return
    arc.Comments.append(Comment(name="RDI URL", value=rdi_url.strip()))


def _assemble_arc(data: ArcBuildData) -> tuple[ARC, tuple[BuildWarning, ...]]:
    """Assemble an ARC object model (including OntologySourceReferences) from build data."""
    inv_id = str(data.investigation_row.identifier)
    arc_inv = map_investigation(data.investigation_row)
    arc = ARC.from_arc_investigation(arc_inv)
    licence = data.investigation_row.licence
    if licence and licence.strip():
        arc.SetLicenseFulltext(licence.strip())
    ontology_registry = OntologySourceRegistry()
    warnings: list[BuildWarning] = []

    relevant_studies = [s for s in data.studies if str(s.investigation_ref) == inv_id]
    relevant_assays = [a for a in data.assays if str(a.investigation_ref) == inv_id]

    study_map = _add_studies_to_arc(arc, investigation_id=inv_id, study_rows=relevant_studies)
    assay_map, assay_warnings = _add_assays_to_arc(arc, inv_id, relevant_assays, study_map, ontology_registry)
    warnings.extend(assay_warnings)
    ctx = _BuildContext(
        study_map=study_map,
        assay_map=assay_map,
        registry=ontology_registry,
        warnings=warnings,
    )

    _add_contacts_to_arc(arc, inv_id, data.contacts, ctx)
    _add_publications_to_arc(arc, inv_id, data.publications, ctx)
    _attach_comments(arc, inv_id, data.comments, ctx)
    _apply_rdi_provenance_comments(arc, data.rdi_url)
    _process_annotation_tables(inv_id, data.annotations, ctx)

    ontology_registry.apply_to_investigation(arc)
    return arc, tuple(warnings)


def build_single_arc_task(data: ArcBuildData) -> ArcBuildResult:
    """Build a single ARC object from data.

    This function is designed to run in a separate process.
    It returns ARC JSON plus structured warnings to minimize memory in the main process.
    """
    try:
        arc, warnings = _assemble_arc(data)
        json_str: str = arc.ToROCrateJsonString()
        del arc
        gc.collect()
        return ArcBuildResult(arc_json=json_str, warnings=warnings)
    except Exception:
        gc.collect()
        raise
