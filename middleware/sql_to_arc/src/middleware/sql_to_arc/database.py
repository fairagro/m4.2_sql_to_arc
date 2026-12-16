"""Database module for SQL-to-ARC."""

import logging
from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from typing import Any, TypeVar, cast

import sqlalchemy
from pydantic import ValidationError
from pydantic.fields import FieldInfo
from sqlalchemy import (
    column,
    func,
    inspect,
    select,
    table,
)
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import DatabaseError, NoSuchTableError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.sql.elements import ColumnElement

from middleware.shared.report import RepositoryScope
from middleware.sql_to_arc.models import (
    AnnotationTableRow,
    AssayRow,
    BaseRow,
    CommentRow,
    ContactRow,
    InvestigationRow,
    MissingRequiredColumnsError,
    PublicationRow,
    RequiredColumnsNullError,
    StudyRow,
)

logger = logging.getLogger(__name__)
RowModel = TypeVar("RowModel", bound=BaseRow)


def _is_missing_relation_error(exc: BaseException, view_name: str) -> bool:
    """Return True when *exc* means the queried view/table is absent.

    PostgreSQL: ``relation "<name>" does not exist``.
    Oracle: ``ORA-00942`` (message usually omits the object name).
    MySQL/MariaDB: ``Table 'db.name' doesn't exist`` (errno 1146).
    MSSQL: ``Invalid object name 'name'`` / ``'dbo.name'``.
    """
    msg = str(exc).lower()
    name = view_name.lower()
    if f'relation "{name}" does not exist' in msg:
        return True
    if "ora-00942" in msg:
        return True
    if "doesn't exist" in msg and "table" in msg and (f".{name}'" in msg or f"'{name}'" in msg):
        return True
    return bool("invalid object name" in msg and (f"'{name}'" in msg or f'"{name}"' in msg or f"dbo.{name}" in msg))


class SchemaValidator:
    """Validator for database schema and structural integrity."""

    def __init__(self, engine: AsyncEngine) -> None:
        """Initialize with database engine."""
        self.engine = engine
        self.resolved_view_names: dict[type[BaseRow], str] = {}

    async def validate_models(self, models: Iterable[type[BaseRow]]) -> None:
        """Validate all provided models against the database schema."""
        async with self.engine.connect() as conn:
            for model in models:
                await self._validate_model(conn, model)

    async def _validate_model(self, conn: AsyncConnection, model: type[BaseRow]) -> None:
        """Validate a single model against its corresponding database view."""
        resolved = await self._resolve_view(conn, model)
        if resolved is None:
            return

        view_name, db_columns = resolved
        self._check_column_presence(model, db_columns)
        await self._check_null_values(conn, model, db_columns, view_name)

    async def _resolve_view(self, conn: AsyncConnection, model: type[BaseRow]) -> tuple[str, set[str]] | None:
        """Pick the canonical view, or the deprecated alias when only that exists."""
        view_name = model.__view_name__
        if not view_name:
            logger.debug("Skipping validation for model %s (no __view_name__)", model.__name__)
            return None

        columns = await self._lookup_columns(conn, view_name)
        if columns is not None:
            self.resolved_view_names[model] = view_name
            return view_name, columns

        deprecated = model.__deprecated_view_name__
        if deprecated:
            alias_columns = await self._lookup_columns(conn, deprecated)
            if alias_columns is not None:
                logger.warning(
                    'View "%s" is deprecated; use "%s" instead. Reading "%s".',
                    deprecated,
                    view_name,
                    deprecated,
                )
                self.resolved_view_names[model] = deprecated
                return deprecated, alias_columns

        logger.warning('Table or view "%s" does not exist or is not accessible.', view_name)
        return None

    @staticmethod
    async def _lookup_columns(conn: AsyncConnection, view_name: str) -> set[str] | None:
        """Retrieve column names, or None when the table or view is missing."""
        try:
            columns = await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_columns(view_name))
            return {col["name"] for col in columns}
        except (ProgrammingError, NoSuchTableError):
            return None

    @staticmethod
    def _is_view_mapped_field(field_info: FieldInfo) -> bool:
        """Return whether the field is part of the SQL view contract (``spec_field``)."""
        json_extra = field_info.json_schema_extra
        return isinstance(json_extra, dict) and "spec_required" in json_extra

    @staticmethod
    def _check_column_presence(model: type[BaseRow], db_columns: set[str]) -> None:
        """Check for missing required/optional columns and extra columns."""
        model_fields = model.model_fields
        view_fields = {name: info for name, info in model_fields.items() if SchemaValidator._is_view_mapped_field(info)}
        missing_required: list[str] = []
        missing_optional: list[str] = []

        for field_name, field_info in view_fields.items():
            if field_name in db_columns:
                continue

            json_extra = field_info.json_schema_extra
            spec_required = json_extra.get("spec_required") if isinstance(json_extra, dict) else None
            is_required = field_info.is_required() if spec_required is None else spec_required

            if is_required and field_info.is_required():
                missing_required.append(field_name)
            else:
                missing_optional.append(field_name)

        if missing_required:
            raise MissingRequiredColumnsError(model.__name__, sorted(missing_required))

        if missing_optional:
            logger.warning(
                'Table "%s" is missing optional columns: %s. Using default values.',
                model.__name__,
                ", ".join(sorted(missing_optional)),
            )

        extra_columns = db_columns - set(view_fields)
        if extra_columns:
            logger.info(
                'Table "%s" contains extra columns not used by model: %s.',
                model.__name__,
                ", ".join(sorted(extra_columns)),
            )

    @staticmethod
    async def _check_null_values(
        conn: AsyncConnection,
        model: type[BaseRow],
        db_columns: set[str],
        view_name: str,
    ) -> None:
        """Check for NULL values in required fields."""
        for field_name, field_info in model.model_fields.items():
            if field_name not in db_columns:
                continue

            json_extra = field_info.json_schema_extra
            spec_required = json_extra.get("spec_required") if isinstance(json_extra, dict) else None
            if spec_required is False:
                continue

            # If not explicitly marked as NOT spec_required, and has no default, it's mandatory
            if spec_required or field_info.is_required():
                allow_override = json_extra.get("spec_override", False) if isinstance(json_extra, dict) else False

                # Use SQLAlchemy select() to count NULLs
                t = table(view_name, column(field_name))
                stmt = select(func.count()).select_from(t).where(column(field_name).is_(None))  # pylint: disable=not-callable
                result = await conn.execute(stmt)
                null_count = result.scalar() or 0

                if null_count > 0:
                    if allow_override:
                        logger.warning(
                            'Table "%s": Column "%s" contains %d NULL values. '
                            "These will be replaced by model defaults due to allow_spec_override=True.",
                            model.__name__,
                            field_name,
                            null_count,
                        )
                    else:
                        raise RequiredColumnsNullError(model.__name__, [field_name])


class Database:
    """Database handler using SQLAlchemy."""

    def __init__(self, connection_string: str) -> None:
        """Initialize database with connection string."""
        # Use modern async drivers for SQLAlchemy connections
        if connection_string.startswith("postgresql://"):
            connection_string = connection_string.replace("postgresql://", "postgresql+psycopg://", 1)
        elif connection_string.startswith("mysql://") or connection_string.startswith("mariadb://"):
            connection_string = connection_string.replace("mysql://", "mysql+aiomysql://", 1).replace(
                "mariadb://", "mysql+aiomysql://", 1
            )
        elif connection_string.startswith("oracle://"):
            connection_string = connection_string.replace("oracle://", "oracle+oracledb_async://", 1)
        elif connection_string.startswith("mssql://"):
            connection_string = connection_string.replace("mssql://", "mssql+aioodbc://", 1)

        self.engine: AsyncEngine = create_async_engine(connection_string, echo=False)
        self.validator = SchemaValidator(self.engine)
        self._schema_validated = False

    def _view_name(self, model: type[BaseRow]) -> str:
        """Return the view chosen at validation, or the canonical name before that."""
        return self.validator.resolved_view_names.get(model, model.__view_name__)

    def _skip_unresolved_view(self, model: type[BaseRow]) -> bool:
        """Return True when validate_schema already determined this view is absent."""
        if not self._schema_validated:
            return False
        if model in self.validator.resolved_view_names:
            return False
        view_name = model.__view_name__
        logger.warning('Table or view "%s" does not exist. Treating as empty.', view_name)
        return True

    async def validate_schema(self) -> None:
        """Validate schema for all known models."""
        models = [
            InvestigationRow,
            StudyRow,
            AssayRow,
            ContactRow,
            PublicationRow,
            CommentRow,
            AnnotationTableRow,
        ]
        # Cast to satisfying the Iterable[type[BaseRow]] requirement
        await self.validator.validate_models(cast(Iterable[type[BaseRow]], models))
        self._schema_validated = True

    @staticmethod
    def _validate_and_map(
        row: RowMapping,
        model: type[RowModel],
        entity_name: str,
    ) -> RowModel | None:
        try:
            validated: RowModel = model.model_validate(dict(row))
            return validated
        except ValidationError as error:
            logger.warning("Skipping %s due to validation error: %s", entity_name, error)
            return None

    async def count_investigations(self) -> int | None:
        """Return the number of rows in the investigation view, or ``None`` if unknown.

        Used to populate ``expected_datasets`` on the harvest report. Failures
        are logged and return ``None`` so callers can omit the wire field.
        """
        view_name = self._view_name(InvestigationRow)
        try:
            async with self.engine.connect() as conn:
                stmt = select(func.count()).select_from(table(view_name))  # pylint: disable=not-callable
                result = await conn.execute(stmt)
                return int(result.scalar() or 0)
        except (ProgrammingError, NoSuchTableError, OSError, RuntimeError) as e:
            logger.warning("Could not count investigations for expected_datasets: %s", e)
            return None

    async def stream_investigations(
        self,
        scope: RepositoryScope,
        limit: int | None = None,
    ) -> AsyncGenerator[InvestigationRow, None]:
        """Stream investigations using a server-side cursor."""
        if self._skip_unresolved_view(InvestigationRow):
            return
        view_name = self._view_name(InvestigationRow)
        try:
            async with self.engine.connect() as conn:
                # Use literal_column("*") to ensure SQLAlchemy generates 'SELECT *'
                # instead of '"<view>"."*"' which can cause issues with some dialects
                # SELECT * has no static column shape; Select[Any] is required.
                query: sqlalchemy.Select[Any] = (
                    select(sqlalchemy.literal_column("*"))
                    .select_from(table(view_name))
                    .execution_options(stream_results=True)
                )
                stream_stmt: sqlalchemy.Select[Any] = query.limit(limit) if limit is not None else query

                # Execute stream to use server-side cursor (prevents loading all rows into RAM)
                result = await conn.stream(stream_stmt)
                async for row in result.mappings():
                    investigation = self._validate_and_map(row, InvestigationRow, "investigation")
                    if investigation is None:
                        raw_id = row.get("identifier")
                        record_id = "unknown" if raw_id is None or raw_id == "" else str(raw_id)
                        scope.record_failed(
                            "Investigation row failed Pydantic validation",
                            record_id=record_id,
                        )
                        continue

                    yield investigation
        except (ProgrammingError, DatabaseError) as e:
            # Missing view across supported dialects (see `_is_missing_relation_error`).
            if _is_missing_relation_error(e, view_name):
                logger.warning('Table or view "%s" does not exist. Treating as empty.', view_name)
            else:
                raise

    async def _stream_by_investigation(
        self,
        model: type[RowModel],
        investigation_ids: list[str],
        entity_name: str,
    ) -> AsyncGenerator[RowModel, None]:
        """Stream related data for a given set of investigation IDs."""
        if not investigation_ids:
            return
        if self._skip_unresolved_view(model):
            return
        view_name = self._view_name(model)
        try:
            async with self.engine.connect() as conn:
                # Use literal_column("*") to select all columns
                c_inv_ref: ColumnElement[str] = column("investigation_ref")
                # SELECT * has no static column shape; Select[Any] is required.
                stream_stmt: sqlalchemy.Select[Any] = (
                    select(sqlalchemy.literal_column("*"))
                    .select_from(table(view_name))
                    .where(c_inv_ref.in_(investigation_ids))
                    .execution_options(stream_results=True)
                )

                result = await conn.stream(stream_stmt)
                async for row in result.mappings():
                    item = self._validate_and_map(row, model, entity_name)
                    if item is not None:
                        yield item
        except (ProgrammingError, DatabaseError) as e:
            if _is_missing_relation_error(e, view_name):
                logger.warning('Table or view "%s" does not exist. Treating as empty.', view_name)
            else:
                raise

    async def stream_studies(self, investigation_ids: list[str]) -> AsyncGenerator[StudyRow, None]:
        """Stream studies for given investigations."""
        async for r in self._stream_by_investigation(StudyRow, investigation_ids, "study"):
            yield r

    async def stream_assays(self, investigation_ids: list[str]) -> AsyncGenerator[AssayRow, None]:
        """Stream assets for given investigations."""
        async for r in self._stream_by_investigation(AssayRow, investigation_ids, "assay"):
            yield r

    async def stream_contacts(self, investigation_ids: list[str]) -> AsyncGenerator[ContactRow, None]:
        """Stream contacts for given investigations."""
        async for r in self._stream_by_investigation(ContactRow, investigation_ids, "contact"):
            yield r

    async def stream_publications(self, investigation_ids: list[str]) -> AsyncGenerator[PublicationRow, None]:
        """Stream publications for given investigations."""
        async for r in self._stream_by_investigation(PublicationRow, investigation_ids, "publication"):
            yield r

    async def stream_comments(self, investigation_ids: list[str]) -> AsyncGenerator[CommentRow, None]:
        """Stream comment rows for given investigations."""
        async for r in self._stream_by_investigation(CommentRow, investigation_ids, "comment"):
            yield r

    async def stream_annotation_tables(self, investigation_ids: list[str]) -> AsyncGenerator[AnnotationTableRow, None]:
        """Stream annotation table rows for given investigations."""
        async for r in self._stream_by_investigation(AnnotationTableRow, investigation_ids, "annotation_table"):
            yield r

    @asynccontextmanager
    async def connect(self) -> AsyncGenerator[AsyncConnection, None]:
        """Context manager for database connection."""
        async with self.engine.connect() as conn:
            yield conn
