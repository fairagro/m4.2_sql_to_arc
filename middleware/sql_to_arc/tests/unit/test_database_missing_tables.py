"""Tests for Database class handling of missing tables and views.

This module tests error handling when database tables or views do not exist,
ensuring that dialect-specific missing-relation errors are caught and logged.
"""

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.exc import DatabaseError, NoSuchTableError, ProgrammingError

from middleware.shared.report import HarvestReport
from middleware.sql_to_arc.database import Database, _is_missing_relation_error


@pytest.mark.parametrize(
    ("message", "view_name", "expected"),
    [
        ('relation "investigation" does not exist', "investigation", True),
        ('RELATION "Investigation" does not exist', "investigation", True),
        ("ORA-00942: table or view does not exist", "investigation", True),
        ("(oracledb.exceptions.DatabaseError) ORA-00942: table or view does not exist", "study", True),
        ("(pymysql.err.ProgrammingError) (1146, \"Table 'rdi.comment' doesn't exist\")", "comment", True),
        ("Table 'comment' doesn't exist", "comment", True),
        ("Invalid object name 'comment'.", "comment", True),
        ("Invalid object name 'dbo.comment'.", "comment", True),
        ("ORA-00904: invalid identifier", "investigation", False),
        ('relation "other" does not exist', "investigation", False),
        ("Table 'rdi.other' doesn't exist", "comment", False),
    ],
)
def test_is_missing_relation_error(message: str, view_name: str, expected: bool) -> None:
    """Missing-relation messages are recognized across supported dialects."""
    assert _is_missing_relation_error(Exception(message), view_name) is expected


@pytest.mark.asyncio
async def test_stream_investigations_missing_table(caplog: pytest.LogCaptureFixture) -> None:
    """Test stream_investigations when the table is missing (PostgreSQL)."""
    with patch("middleware.sql_to_arc.database.create_async_engine") as mock_engine:
        mock_conn = AsyncMock()
        mock_engine.return_value.connect.return_value.__aenter__.return_value = mock_conn

        error_msg = 'relation "investigation" does not exist'
        mock_conn.stream.side_effect = ProgrammingError("SELECT", {}, Exception(error_msg))

        db = Database("postgresql://localhost/db")
        scope = HarvestReport().open_repository("test")
        results = [row async for row in db.stream_investigations(scope=scope)]

        assert len(results) == 0
        assert 'Table or view "investigation" does not exist' in caplog.text


@pytest.mark.asyncio
async def test_stream_investigations_missing_table_oracle(caplog: pytest.LogCaptureFixture) -> None:
    """Test stream_investigations when Oracle reports ORA-00942."""
    with patch("middleware.sql_to_arc.database.create_async_engine") as mock_engine:
        mock_conn = AsyncMock()
        mock_engine.return_value.connect.return_value.__aenter__.return_value = mock_conn

        error_msg = "ORA-00942: table or view does not exist"
        mock_conn.stream.side_effect = DatabaseError("SELECT", {}, Exception(error_msg))

        db = Database("oracle+oracledb_async://localhost/db")
        scope = HarvestReport().open_repository("test")
        results = [row async for row in db.stream_investigations(scope=scope)]

        assert len(results) == 0
        assert 'Table or view "investigation" does not exist' in caplog.text


@pytest.mark.asyncio
async def test_stream_comments_missing_table(caplog: pytest.LogCaptureFixture) -> None:
    """Test stream_comments when the comment view is missing (PostgreSQL)."""
    with patch("middleware.sql_to_arc.database.create_async_engine") as mock_engine:
        mock_conn = AsyncMock()
        mock_engine.return_value.connect.return_value.__aenter__.return_value = mock_conn

        error_msg = 'relation "comment" does not exist'
        mock_conn.stream.side_effect = ProgrammingError("SELECT", {}, Exception(error_msg))

        db = Database("postgresql://localhost/db")
        results = [row async for row in db.stream_comments(["1"])]

        assert len(results) == 0
        assert 'Table or view "comment" does not exist' in caplog.text


@pytest.mark.asyncio
async def test_stream_comments_missing_table_mysql(caplog: pytest.LogCaptureFixture) -> None:
    """Test stream_comments when MySQL reports a missing comment table."""
    with patch("middleware.sql_to_arc.database.create_async_engine") as mock_engine:
        mock_conn = AsyncMock()
        mock_engine.return_value.connect.return_value.__aenter__.return_value = mock_conn

        error_msg = "(pymysql.err.ProgrammingError) (1146, \"Table 'rdi.comment' doesn't exist\")"
        mock_conn.stream.side_effect = ProgrammingError("SELECT", {}, Exception(error_msg))

        db = Database("mysql://localhost/db")
        results = [row async for row in db.stream_comments(["1"])]

        assert len(results) == 0
        assert 'Table or view "comment" does not exist' in caplog.text


@pytest.mark.asyncio
async def test_stream_comments_skips_after_validation_marks_absent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """After validate_schema skips an absent comment view, stream must not query it."""
    with patch("middleware.sql_to_arc.database.create_async_engine") as mock_engine:
        mock_conn = AsyncMock()
        mock_engine.return_value.connect.return_value.__aenter__.return_value = mock_conn
        mock_conn.run_sync = AsyncMock(side_effect=NoSuchTableError("comment"))

        db = Database("postgresql://localhost/db")
        await db.validate_schema()
        mock_conn.stream.reset_mock()

        results = [row async for row in db.stream_comments(["1"])]

        assert results == []
        mock_conn.stream.assert_not_called()
        assert 'Table or view "comment" does not exist' in caplog.text


@pytest.mark.asyncio
async def test_stream_annotation_tables_missing_table(caplog: pytest.LogCaptureFixture) -> None:
    """Test stream_annotation_tables when the table is missing (PostgreSQL)."""
    with patch("middleware.sql_to_arc.database.create_async_engine") as mock_engine:
        mock_conn = AsyncMock()
        mock_engine.return_value.connect.return_value.__aenter__.return_value = mock_conn

        error_msg = 'relation "annotation_table" does not exist'
        mock_conn.stream.side_effect = ProgrammingError("SELECT", {}, Exception(error_msg))

        db = Database("postgresql://localhost/db")
        results = [row async for row in db.stream_annotation_tables(["1"])]

        assert len(results) == 0
        assert 'Table or view "annotation_table" does not exist' in caplog.text


@pytest.mark.asyncio
async def test_stream_annotation_tables_missing_table_oracle(caplog: pytest.LogCaptureFixture) -> None:
    """Test stream_annotation_tables when Oracle reports ORA-00942."""
    with patch("middleware.sql_to_arc.database.create_async_engine") as mock_engine:
        mock_conn = AsyncMock()
        mock_engine.return_value.connect.return_value.__aenter__.return_value = mock_conn

        error_msg = "ORA-00942: table or view does not exist"
        mock_conn.stream.side_effect = DatabaseError("SELECT", {}, Exception(error_msg))

        db = Database("oracle+oracledb_async://localhost/db")
        results = [row async for row in db.stream_annotation_tables(["1"])]

        assert len(results) == 0
        assert 'Table or view "annotation_table" does not exist' in caplog.text
