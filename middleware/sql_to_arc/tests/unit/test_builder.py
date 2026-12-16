"""Unit tests for the ARC builder module."""

import json
import logging
import pickle

import pytest
from arctrl import ArcTable, CompositeCell, CompositeHeader, IOType, OntologyAnnotation

from middleware.shared.json_types import JsonObject, JsonValue
from middleware.sql_to_arc.builder import (
    _IO_TYPE_MAP,
    DuplicateAssayRowError,
    DuplicateStudyRowError,
    _assemble_arc,
    _build_column_cells,
    _build_header,
    _build_single_cell,
    _empty_cell_for_header,
    build_single_arc_task,
)
from middleware.sql_to_arc.context import ArcBuildData
from middleware.sql_to_arc.models import (
    AnnotationTableRow,
    AssayRow,
    CommentRow,
    ContactRow,
    InvestigationRow,
    PublicationRow,
    StudyRow,
)
from middleware.sql_to_arc.ontology import OntologySourceRegistry


@pytest.fixture
def sample_investigation() -> JsonObject:
    """Return a sample investigation dictionary."""
    return {
        "identifier": "inv1",
        "title": "Inv Title",
        "description_text": "Inv Desc",
        "submission_date": None,
        "public_release_date": None,
    }


@pytest.fixture
def sample_studies() -> list[JsonObject]:
    """Return a list of sample study dictionaries."""
    return [
        {
            "identifier": "sty1",
            "investigation_ref": "inv1",
            "title": "Study Title",
            "description_text": "Study Desc",
            "submission_date": None,
            "public_release_date": None,
        }
    ]


@pytest.fixture
def sample_assays() -> list[JsonObject]:
    """Return a list of sample assay dictionaries."""
    return [
        {
            "identifier": "asy1",
            "investigation_ref": "inv1",
            "measurement_type_term": "MType",
            "measurement_type_uri": "http://mtype",
            "technology_type_term": "TType",
            "technology_type_uri": "http://ttype",
            # Link to study sty1
            "study_ref": '["sty1"]',
            "technology_platform": "Platform",
        }
    ]


@pytest.fixture
def sample_contacts() -> list[JsonObject]:
    """Return a list of sample contact dictionaries."""
    return [
        {
            "last_name": "Doe",
            "first_name": "John",
            "investigation_ref": "inv1",
            "target_type": "investigation",
            "target_ref": None,
        },
        {
            "last_name": "Smith",
            "first_name": "Jane",
            "investigation_ref": "inv1",
            "target_type": "study",
            "target_ref": "sty1",
        },
    ]


@pytest.fixture
def sample_publications() -> list[JsonObject]:
    """Return a list of sample publication dictionaries."""
    return [
        {
            "title": "Inv Pub",
            "investigation_ref": "inv1",
            "target_type": "investigation",
            "target_ref": None,
        },
        {
            "title": "Study Pub",
            "investigation_ref": "inv1",
            "target_type": "study",
            "target_ref": "sty1",
        },
    ]


def test_build_simple_arc(sample_investigation: JsonObject) -> None:
    """Test building a basic ARC structure from investigation data."""
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[],
        assays=[],
        contacts=[],
        publications=[],
        annotations=[],
    )
    arc_json = build_single_arc_task(arc_data).arc_json
    assert isinstance(arc_json, str)

    res = json.loads(arc_json)
    # RO-Crate JSON-LD usually has a @graph
    graph = res.get("@graph", [])
    # Find the investigation (Dataset with identifier or specific type)
    inv = next((item for item in graph if item.get("@id") == "inv1" or item.get("identifier") == "inv1"), None)
    assert inv is not None


def test_build_arc_writes_rdi_url_comment(sample_investigation: JsonObject) -> None:
    """Configured rdi_url must appear as investigation Comment 'RDI URL' in RO-Crate JSON."""
    rdi_url = "https://edaphobase.org"
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[],
        assays=[],
        contacts=[],
        publications=[],
        annotations=[],
        rdi_url=rdi_url,
    )
    res = json.loads(build_single_arc_task(arc_data).arc_json)
    graph = res.get("@graph", [])
    rdi_comments = [item for item in graph if item.get("@type") == "Comment" and item.get("name") == "RDI URL"]
    assert len(rdi_comments) == 1
    assert rdi_comments[0].get("text") == rdi_url
    # No empty RDI Description comment — config has no description field yet
    assert not any(item.get("name") == "RDI Description" for item in graph if item.get("@type") == "Comment")


def test_build_arc_omits_rdi_url_comment_when_blank(sample_investigation: JsonObject) -> None:
    """Blank rdi_url must not emit an empty RDI URL comment."""
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[],
        assays=[],
        contacts=[],
        publications=[],
        annotations=[],
        rdi_url="   ",
    )
    res = json.loads(build_single_arc_task(arc_data).arc_json)
    graph = res.get("@graph", [])
    assert not any(item.get("name") == "RDI URL" for item in graph if item.get("@type") == "Comment")


def _license_text(arc_json: str) -> str | None:
    """Return the RO-Crate package licence text."""
    graph = json.loads(arc_json).get("@graph", [])
    for item in graph:
        if isinstance(item, dict) and item.get("@id") in {"LICENSE", "#LICENSE"}:
            text = item.get("text")
            return text if isinstance(text, str) else None
    return None


def test_build_arc_rejects_assay_rows_split_by_study_link(sample_investigation: JsonObject) -> None:
    """Two assay rows that differ only in study_ref must fail instead of merging links."""
    studies = [
        StudyRow.model_validate({
            "identifier": "sty1",
            "investigation_ref": "inv1",
            "title": "Study 1",
        }),
        StudyRow.model_validate({
            "identifier": "sty2",
            "investigation_ref": "inv1",
            "title": "Study 2",
        }),
    ]
    shared_assay_id = "4740ff3d0c615791c7e794c18d64d9a3"
    assays = [
        AssayRow.model_validate({
            "identifier": shared_assay_id,
            "investigation_ref": "inv1",
            "study_ref": '["sty1"]',
        }),
        AssayRow.model_validate({
            "identifier": shared_assay_id,
            "investigation_ref": "inv1",
            "study_ref": '["sty2"]',
        }),
    ]
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=studies,
        assays=assays,
        contacts=[],
        publications=[],
        annotations=[],
    )
    with pytest.raises(DuplicateAssayRowError) as exc_info:
        build_single_arc_task(arc_data)
    assert exc_info.value.assay_id == shared_assay_id
    assert "study_ref" in exc_info.value.fields


def test_build_arc_rejects_exact_duplicate_assay_rows(sample_investigation: JsonObject) -> None:
    """An exact second assay row for the same identifier must fail the build."""
    assay = {
        "identifier": "assay-exact",
        "investigation_ref": "inv1",
        "study_ref": '["sty1"]',
        "title": "Same",
    }
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[],
        assays=[AssayRow.model_validate(assay), AssayRow.model_validate(assay)],
        contacts=[],
        publications=[],
        annotations=[],
    )
    with pytest.raises(DuplicateAssayRowError) as exc_info:
        build_single_arc_task(arc_data)
    assert exc_info.value.fields == ["duplicate row"]


def test_build_arc_sets_licence_fulltext(sample_investigation: JsonObject) -> None:
    """A non-empty investigation licence becomes the ARC package licence text."""
    row = dict(sample_investigation)
    row["licence"] = " CC BY 4.0 "
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(row),
        studies=[],
        assays=[],
        contacts=[],
        publications=[],
        annotations=[],
    )
    assert _license_text(build_single_arc_task(arc_data).arc_json) == "CC BY 4.0"


def test_build_arc_keeps_default_licence_when_blank(sample_investigation: JsonObject) -> None:
    """Blank or missing licence keeps the ARCtrl default package licence text."""
    row = dict(sample_investigation)
    row["licence"] = "   "
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(row),
        studies=[],
        assays=[],
        contacts=[],
        publications=[],
        annotations=[],
    )
    assert _license_text(build_single_arc_task(arc_data).arc_json) == "ALL RIGHTS RESERVED BY THE AUTHORS"


def test_build_arc_deduplicates_study_rows(
    sample_investigation: JsonObject,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Duplicate vStudy rows with the same identifier must not call AddRegisteredStudy twice."""
    shared_study_id = "ea195a914ab1df58a84f29a7cf64a1a6"
    studies = [
        StudyRow.model_validate({
            "identifier": shared_study_id,
            "investigation_ref": "inv1",
            "title": "Study A",
        }),
        StudyRow.model_validate({
            "identifier": shared_study_id,
            "investigation_ref": "inv1",
            "title": "Study A",
        }),
    ]
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=studies,
        assays=[],
        contacts=[],
        publications=[],
        annotations=[],
    )
    with caplog.at_level(logging.WARNING, logger="middleware.sql_to_arc.builder"):
        arc_json = build_single_arc_task(arc_data).arc_json
    res = json.loads(arc_json)
    graph = res.get("@graph", [])
    study_nodes = [
        item for item in graph if item.get("@id") == shared_study_id or item.get("identifier") == shared_study_id
    ]
    assert len(study_nodes) == 1
    warning_records = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warning_records) == 1
    assert "skipped 1 duplicate vStudy row" in warning_records[0].message


def test_build_arc_raises_on_conflicting_duplicate_study_rows(
    sample_investigation: JsonObject,
) -> None:
    """Duplicate study identifiers with conflicting metadata must raise."""
    shared_study_id = "dup-study"
    studies = [
        StudyRow.model_validate({
            "identifier": shared_study_id,
            "investigation_ref": "inv1",
            "title": "Title A",
        }),
        StudyRow.model_validate({
            "identifier": shared_study_id,
            "investigation_ref": "inv1",
            "title": "Title B",
        }),
    ]
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=studies,
        assays=[],
        contacts=[],
        publications=[],
        annotations=[],
    )
    with pytest.raises(DuplicateStudyRowError) as exc_info:
        build_single_arc_task(arc_data)
    assert exc_info.value.study_id == shared_study_id
    assert "title" in exc_info.value.fields


def test_build_arc_warns_on_missing_first_name(
    sample_investigation: JsonObject,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Contacts without first_name must serialize with an aggregated warning."""
    contacts = [
        ContactRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "investigation",
            "last_name": "Müller",
        }),
        ContactRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "investigation",
            "first_name": "Anna",
            "last_name": "Schmidt",
        }),
    ]
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[],
        assays=[],
        contacts=contacts,
        publications=[],
        annotations=[],
    )
    with caplog.at_level(logging.WARNING, logger="middleware.sql_to_arc.builder"):
        result = build_single_arc_task(arc_data)
    warning_records = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warning_records) == 1
    assert "no first_name" in warning_records[0].message
    assert "1 contact" in warning_records[0].message
    assert "inv1" in warning_records[0].message
    assert len(result.warnings) == 1
    assert result.warnings[0].kind == "contact_missing_given_name"


def test_build_arc_warns_on_native_json_roles(
    sample_investigation: JsonObject,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Native JSON roles from some RDI exports must be coerced with one aggregated warning."""
    roles_list = [{"term": "Author", "uri": "http://example.org/obo/NCIT_C42781", "version": ""}]
    contacts = [
        ContactRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "investigation",
            "first_name": "Anna",
            "last_name": "Müller",
            "roles": roles_list,
        }),
        ContactRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "investigation",
            "first_name": "Bob",
            "last_name": "Schmidt",
            "roles": json.dumps([{"term": "Curator", "uri": "http://example.org", "version": ""}]),
        }),
    ]
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[],
        assays=[],
        contacts=contacts,
        publications=[],
        annotations=[],
    )
    with caplog.at_level(logging.WARNING, logger="middleware.sql_to_arc.builder"):
        result = build_single_arc_task(arc_data)
    warning_records = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warning_records) == 1
    assert "native JSON roles" in warning_records[0].message
    assert "1 contact" in warning_records[0].message
    assert "inv1" in warning_records[0].message
    assert len(result.warnings) == 1
    assert result.warnings[0].kind == "contact_native_roles"


def test_build_arc_warns_on_plain_study_ref(
    sample_investigation: JsonObject,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Plain-text study_ref must coerce and emit a structured plain_study_ref warning."""
    studies = [
        StudyRow.model_validate({
            "identifier": "sty1",
            "investigation_ref": "inv1",
            "title": "Study 1",
        }),
    ]
    assays = [
        AssayRow.model_validate({
            "identifier": "asy-plain",
            "investigation_ref": "inv1",
            "study_ref": "sty1",
        }),
    ]
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=studies,
        assays=assays,
        contacts=[],
        publications=[],
        annotations=[],
    )
    with caplog.at_level(logging.WARNING, logger="middleware.sql_to_arc.builder"):
        result = build_single_arc_task(arc_data)
    assert result.arc_json
    assert any(w.kind == "plain_study_ref" for w in result.warnings)
    assert any("plain-text study_ref" in r.message for r in caplog.records if r.levelno == logging.WARNING)


def test_duplicate_assay_row_error_pickle_roundtrip() -> None:
    """Exception must unpickle across process pool workers with assay_id and fields intact."""
    err = DuplicateAssayRowError("assay-1", ["title", "description_text"])
    restored = pickle.loads(pickle.dumps(err))
    assert isinstance(restored, DuplicateAssayRowError)
    assert restored.assay_id == "assay-1"
    assert restored.fields == ["title", "description_text"]
    assert "assay-1" in str(restored)


def test_build_arc_raises_on_conflicting_duplicate_assay_rows(
    sample_investigation: JsonObject,
) -> None:
    """Duplicate identifier with differing metadata must fail the investigation build."""
    shared_assay_id = "assay-conflict"
    assays = [
        AssayRow.model_validate({
            "identifier": shared_assay_id,
            "investigation_ref": "inv1",
            "study_ref": "sty1",
            "title": "First title",
        }),
        AssayRow.model_validate({
            "identifier": shared_assay_id,
            "investigation_ref": "inv1",
            "study_ref": "sty2",
            "title": "Second title",
        }),
    ]
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[],
        assays=assays,
        contacts=[],
        publications=[],
        annotations=[],
    )
    with pytest.raises(DuplicateAssayRowError, match=shared_assay_id) as exc_info:
        build_single_arc_task(arc_data)
    assert "title" in exc_info.value.fields


def test_build_arc_with_study_and_assay(
    sample_investigation: JsonObject, sample_studies: list[JsonObject], sample_assays: list[JsonObject]
) -> None:
    """Test building an ARC with nested study and assay structures."""
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[StudyRow.model_validate(s) for s in sample_studies],
        assays=[AssayRow.model_validate(a) for a in sample_assays],
        contacts=[],
        publications=[],
        annotations=[],
    )
    arc_json = build_single_arc_task(arc_data).arc_json
    res = json.loads(arc_json)
    graph = res.get("@graph", [])

    # Check for study and assay in the graph
    study = next((item for item in graph if item.get("@id") == "sty1" or item.get("identifier") == "sty1"), None)
    assay = next((item for item in graph if item.get("@id") == "asy1" or item.get("identifier") == "asy1"), None)

    assert study is not None
    assert assay is not None


def test_build_arc_with_contacts_and_pubs(
    sample_investigation: JsonObject,
    sample_studies: list[JsonObject],
    sample_contacts: list[JsonObject],
    sample_publications: list[JsonObject],
) -> None:
    """Test building an ARC with contacts and publications at both investigation and study levels."""
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[StudyRow.model_validate(s) for s in sample_studies],
        assays=[],
        contacts=[ContactRow.model_validate(c) for c in sample_contacts],
        publications=[PublicationRow.model_validate(p) for p in sample_publications],
        annotations=[],
    )
    arc_json = build_single_arc_task(arc_data).arc_json
    res = json.loads(arc_json)
    graph = res.get("@graph", [])

    # Check for contacts (usually Person type)
    doe = next((item for item in graph if item.get("familyName") == "Doe"), None)
    smith = next((item for item in graph if item.get("familyName") == "Smith"), None)

    assert doe is not None
    assert smith is not None


def test_build_ignores_irrelevant_data(sample_investigation: JsonObject) -> None:
    """Test that data linked to other investigations is correctly filtered out."""
    # Data for other investigation
    other_study = {
        "identifier": "styX",
        "investigation_ref": "inv2",
        "title": "Other Study",
    }

    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[StudyRow.model_validate(other_study)],
        assays=[],
        contacts=[],
        publications=[],
        annotations=[],
    )
    arc_json = build_single_arc_task(arc_data).arc_json
    res = json.loads(arc_json)
    graph = res.get("@graph", [])

    # Check that styX is NOT in the graph
    sty_x = next((item for item in graph if item.get("@id") == "styX" or item.get("identifier") == "styX"), None)
    assert sty_x is None


# ---------------------------------------------------------------------------
# Helpers to build minimal AnnotationTableRow dicts
# ---------------------------------------------------------------------------


def _ann_row(**overrides: JsonValue) -> JsonObject:
    """Return a minimal AnnotationTableRow dict, optionally overriding any field."""
    base: JsonObject = {
        "investigation_ref": "inv1",
        "target_type": "study",
        "target_ref": "sty1",
        "table_name": "T",
        "column_type": "input",
        "row_index": 0,
        "column_io_type": None,
        "cell_value": None,
        "cell_annotation_term": None,
        "cell_annotation_uri": None,
        "cell_annotation_version": None,
        "column_annotation_term": None,
        "column_annotation_uri": None,
        "column_annotation_version": None,
        "column_value": None,
    }
    base.update(overrides)
    return base


def _row(data: JsonObject) -> AnnotationTableRow:
    """Validate a dict into an AnnotationTableRow."""
    return AnnotationTableRow.model_validate(data)


# ---------------------------------------------------------------------------
# IOType mapping tests
# ---------------------------------------------------------------------------


class TestIOTypeMapping:
    """_IO_TYPE_MAP translates snake_case DB values to canonical ARCitect strings."""

    @staticmethod
    @pytest.mark.parametrize(
        ("db_value", "canonical"),
        [
            ("source_name", "Source Name"),
            ("sample_name", "Sample Name"),
            ("data", "Data"),
            ("material_name", "Material"),
        ],
    )
    def test_map_covers_all_db_values(db_value: str, canonical: str) -> None:
        """Each DB snake_case value maps to the expected canonical ARCitect string."""
        assert _IO_TYPE_MAP[db_value] == canonical

    @staticmethod
    @pytest.mark.parametrize(
        ("db_value", "expected_tag"),
        [
            ("source_name", 0),  # IOType.Source
            ("sample_name", 1),  # IOType.Sample
            ("data", 2),  # IOType.Data
            ("material_name", 3),  # IOType.Material
        ],
    )
    def test_build_header_input_uses_named_iotype(db_value: str, expected_tag: int) -> None:
        """DB values must produce a named IOType (tag 0–3), never FreeType (tag 4)."""
        key = ("input", db_value, None, None, None, None, None)
        header = _build_header(key)
        assert header is not None
        assert header.is_input
        assert header.fields[0].tag == expected_tag

    @staticmethod
    @pytest.mark.parametrize(
        ("db_value", "expected_tag"),
        [
            ("sample_name", 1),
            ("data", 2),
            ("material_name", 3),
        ],
    )
    def test_build_header_output_uses_named_iotype(db_value: str, expected_tag: int) -> None:
        """DB output values must also produce a named IOType, never FreeType."""
        key = ("output", db_value, None, None, None, None, None)
        header = _build_header(key)
        assert header is not None
        assert header.is_output
        assert header.fields[0].tag == expected_tag

    @staticmethod
    def test_missing_io_type_defaults_to_source_name_for_input() -> None:
        """Missing column_io_type falls back to 'Source Name' (tag 0) for input."""
        key = ("input", None, None, None, None, None, None)
        header = _build_header(key)
        assert header is not None
        assert header.is_input
        assert header.fields[0].tag == 0

    @staticmethod
    def test_missing_io_type_defaults_to_sample_name_for_output() -> None:
        """Missing column_io_type falls back to 'Sample Name' (tag 1) for output."""
        key = ("output", None, None, None, None, None, None)
        header = _build_header(key)
        assert header is not None
        assert header.is_output
        assert header.fields[0].tag == 1


# ---------------------------------------------------------------------------
# Data cell tests
# ---------------------------------------------------------------------------


class TestDataCellBuilding:
    """_build_single_cell must emit CompositeCell.data() for data-typed IO columns."""

    @staticmethod
    def test_data_cell_has_correct_file_path() -> None:
        """A data-typed output column must produce a DataCell with the file path set."""
        header = CompositeHeader.output(IOType.of_string("Data"))
        row = _row(_ann_row(column_type="output", column_io_type="data", cell_value="raw.fastq.gz"))
        cell = _build_single_cell(row, header)
        assert cell.is_data
        assert cell.AsData.FilePath == "raw.fastq.gz"

    @staticmethod
    def test_data_cell_empty_when_no_cell_value() -> None:
        """A data-typed column with no cell_value must produce an empty DataCell, not a crash."""
        header = CompositeHeader.output(IOType.of_string("Data"))
        row = _row(_ann_row(column_type="output", column_io_type="data", cell_value=None))
        cell = _build_single_cell(row, header)
        assert cell.is_data
        assert cell.AsData.FilePath is None

    @staticmethod
    def test_source_name_column_emits_free_text() -> None:
        """A source_name input column must produce a free-text cell, not a DataCell."""
        header = CompositeHeader.input(IOType.of_string("Source Name"))
        row = _row(_ann_row(column_type="input", column_io_type="source_name", cell_value="SourceA"))
        cell = _build_single_cell(row, header)
        assert cell.is_free_text

    @staticmethod
    def test_sample_name_column_emits_free_text() -> None:
        """A sample_name output column must produce a free-text cell, not a DataCell."""
        header = CompositeHeader.output(IOType.of_string("Sample Name"))
        row = _row(_ann_row(column_type="output", column_io_type="sample_name", cell_value="SampleB"))
        cell = _build_single_cell(row, header)
        assert cell.is_free_text


def test_build_arc_attaches_ordered_comments_to_five_targets(
    sample_investigation: JsonObject,
    sample_studies: list[JsonObject],
    sample_assays: list[JsonObject],
    sample_contacts: list[JsonObject],
    sample_publications: list[JsonObject],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Comments attach to investigation/study/assay/contact/publication; order follows row_index."""
    contacts = [ContactRow.model_validate(c) for c in sample_contacts]
    contacts[0] = ContactRow.model_validate({**sample_contacts[0], "email": "john.doe@example.org"})
    publications = [
        PublicationRow.model_validate({**sample_publications[0], "doi": "10.1000/inv"}),
        PublicationRow.model_validate(sample_publications[1]),
    ]
    comments = [
        CommentRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "investigation",
            "name": "second",
            "value": "2",
            "row_index": 1,
        }),
        CommentRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "investigation",
            "name": "first",
            "value": "1",
            "row_index": 0,
        }),
        CommentRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "study",
            "target_ref": "sty1",
            "name": "study-note",
            "value": "s",
        }),
        CommentRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "assay",
            "target_ref": "asy1",
            "name": "assay-note",
            "value": "a",
        }),
        CommentRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "contact",
            "target_ref": "john.doe@example.org",
            "name": "person-note",
            "value": "p",
        }),
        CommentRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "publication",
            "target_ref": "10.1000/inv",
            "name": "pub-note",
            "value": "u",
        }),
        CommentRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "study",
            "target_ref": "missing-study",
            "name": "skip-me",
            "value": "x",
        }),
    ]
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[StudyRow.model_validate(s) for s in sample_studies],
        assays=[AssayRow.model_validate(a) for a in sample_assays],
        contacts=contacts,
        publications=publications,
        annotations=[],
        comments=comments,
    )

    with caplog.at_level(logging.WARNING):
        arc, _warnings = _assemble_arc(arc_data)

    inv_names = [c.Name for c in arc.Comments]
    assert inv_names[:2] == ["first", "second"]
    assert arc.Studies[0].Comments[0].Name == "study-note"
    assert arc.Assays[0].Comments[0].Name == "assay-note"
    assert arc.Contacts[0].Comments[0].Name == "person-note"
    assert arc.Publications[0].Comments[0].Name == "pub-note"
    assert "does not exist" in caplog.text
    assert "skip-me" in caplog.text

    graph = json.loads(arc.ToROCrateJsonString()).get("@graph", [])
    crate_comments = {(item.get("name"), item.get("text")) for item in graph if item.get("@type") == "Comment"}
    assert ("first", "1") in crate_comments
    assert ("second", "2") in crate_comments
    assert ("study-note", "s") in crate_comments
    assert ("assay-note", "a") in crate_comments
    assert ("pub-note", "u") in crate_comments


def test_build_arc_attaches_contact_comment_to_all_key_matches(
    sample_investigation: JsonObject,
    sample_studies: list[JsonObject],
) -> None:
    """Same email on investigation and study receives the contact comment on both Persons."""
    contacts = [
        ContactRow.model_validate({
            "last_name": "Doe",
            "first_name": "John",
            "email": "john.doe@example.org",
            "investigation_ref": "inv1",
            "target_type": "investigation",
        }),
        ContactRow.model_validate({
            "last_name": "Doe",
            "first_name": "John",
            "email": "john.doe@example.org",
            "investigation_ref": "inv1",
            "target_type": "study",
            "target_ref": "sty1",
        }),
    ]
    comments = [
        CommentRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "contact",
            "target_ref": "John.Doe@Example.org",
            "name": "person-note",
            "value": "p",
        }),
    ]
    arc, _warnings = _assemble_arc(
        ArcBuildData(
            investigation_row=InvestigationRow.model_validate(sample_investigation),
            studies=[StudyRow.model_validate(s) for s in sample_studies],
            assays=[],
            contacts=contacts,
            publications=[],
            annotations=[],
            comments=comments,
        )
    )

    assert [(c.Name, c.Value) for c in arc.Contacts[0].Comments] == [("person-note", "p")]
    assert [(c.Name, c.Value) for c in arc.Studies[0].Contacts[0].Comments] == [("person-note", "p")]


def test_build_arc_merges_equivalent_investigation_comment_refs(
    sample_investigation: JsonObject,
) -> None:
    """NULL and investigation-id target_ref share one row_index sort for investigation comments."""
    comments = [
        CommentRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "investigation",
            "target_ref": "inv1",
            "name": "second",
            "value": "2",
            "row_index": 1,
        }),
        CommentRow.model_validate({
            "investigation_ref": "inv1",
            "target_type": "investigation",
            "target_ref": None,
            "name": "first",
            "value": "1",
            "row_index": 0,
        }),
    ]
    arc, _warnings = _assemble_arc(
        ArcBuildData(
            investigation_row=InvestigationRow.model_validate(sample_investigation),
            studies=[],
            assays=[],
            contacts=[],
            publications=[],
            annotations=[],
            comments=comments,
        )
    )

    assert [c.Name for c in arc.Comments] == ["first", "second"]


def test_build_arc_view_rdi_url_wins_over_config(sample_investigation: JsonObject) -> None:
    """View Comment named RDI URL suppresses the config-derived Comment."""
    arc_data = ArcBuildData(
        investigation_row=InvestigationRow.model_validate(sample_investigation),
        studies=[],
        assays=[],
        contacts=[],
        publications=[],
        annotations=[],
        comments=[
            CommentRow.model_validate({
                "investigation_ref": "inv1",
                "target_type": "investigation",
                "name": "RDI URL",
                "value": "https://from-view.example",
            })
        ],
        rdi_url="https://from-config.example",
    )
    graph = json.loads(build_single_arc_task(arc_data).arc_json).get("@graph", [])
    rdi_comments = [item for item in graph if item.get("@type") == "Comment" and item.get("name") == "RDI URL"]
    assert len(rdi_comments) == 1
    assert rdi_comments[0].get("text") == "https://from-view.example"


# ---------------------------------------------------------------------------
# Empty cells under term headers (issue #391)
# ---------------------------------------------------------------------------


class TestEmptyTermColumnCells:
    """Gaps in measured values must not poison a term column with free_text("")."""

    @staticmethod
    def test_empty_cell_for_parameter_is_empty_term() -> None:
        """Null value+term under a Parameter header MUST yield empty_term, not free_text("")."""
        header = CompositeHeader.parameter(OntologyAnnotation("Plant Height", "", ""))
        row = _row(
            _ann_row(
                column_type="parameter",
                column_annotation_term="Plant Height",
                cell_value=None,
                cell_annotation_term=None,
            )
        )
        cell = _build_single_cell(row, header)
        assert cell.is_term
        assert cell == CompositeCell.empty_term

    @staticmethod
    def test_empty_cell_for_input_stays_free_text() -> None:
        """Null cells under free-text IO headers MUST keep free_text("")."""
        header = CompositeHeader.input(IOType.of_string("Source Name"))
        row = _row(_ann_row(column_type="input", column_io_type="source_name", cell_value=None))
        cell = _build_single_cell(row, header)
        assert cell.is_free_text
        assert cell == CompositeCell.free_text("")

    @staticmethod
    def test_unitized_column_allows_empty_term_gap() -> None:
        """A Parameter column with one unitized and one empty cell MUST AddColumn successfully."""
        header = CompositeHeader.parameter(OntologyAnnotation("Plant Height", "", ""))
        registry = OntologySourceRegistry()
        filled = _row(
            _ann_row(
                row_index=0,
                column_type="parameter",
                column_annotation_term="Plant Height",
                cell_value="103",
                cell_annotation_term="cm",
                cell_annotation_uri="http://purl.obolibrary.org/obo/UO_0000015",
            )
        )
        empty = _row(
            _ann_row(
                row_index=1,
                column_type="parameter",
                column_annotation_term="Plant Height",
                cell_value=None,
                cell_annotation_term=None,
            )
        )
        cells = _build_column_cells({0: filled, 1: empty}, max_row_idx=1, header=header, registry=registry)
        assert cells[0].is_unitized
        assert cells[1] == CompositeCell.empty_term
        table = ArcTable.init("growth")
        table.AddColumn(header, cells)  # must not raise ValidateAgainstHeader

    @staticmethod
    def test_missing_row_index_uses_empty_term_for_parameter() -> None:
        """A gap in row indices under a term header MUST pad with empty_term."""
        header = CompositeHeader.parameter(OntologyAnnotation("Plant Height", "", ""))
        registry = OntologySourceRegistry()
        filled = _row(
            _ann_row(
                row_index=1,
                column_type="parameter",
                column_annotation_term="Plant Height",
                cell_value="103",
                cell_annotation_term="cm",
                cell_annotation_uri="http://purl.obolibrary.org/obo/UO_0000015",
            )
        )
        cells = _build_column_cells({1: filled}, max_row_idx=1, header=header, registry=registry)
        assert cells[0] == _empty_cell_for_header(header)
        assert cells[0] == CompositeCell.empty_term
        table = ArcTable.init("growth")
        table.AddColumn(header, cells)
