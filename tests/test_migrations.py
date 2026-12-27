"""AC-062: the schema builds from empty and matches the models; revisions round-trip."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from app.db.base import Base
from app.db.session import engine
from tests.conftest import alembic_config

BASELINE_REVISION = "ee485d8cfad4"  # the two pre-Phase-1 revisions are never edited (DB-072)
EXPECTED_TABLES = {
    "users", "clients", "tasks", "monthly_billing", "task_history", "chat_messages",
    "chat_reactions",
}


def test_single_linear_head():
    script = ScriptDirectory.from_config(alembic_config())
    assert len(script.get_heads()) == 1


def test_migrated_schema_has_exactly_the_expected_tables():
    names = set(inspect(engine).get_table_names()) - {"alembic_version"}
    assert names == EXPECTED_TABLES


def test_migrated_schema_matches_models():
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        diff = compare_metadata(context, Base.metadata)
    assert diff == []


def test_phase1_revisions_round_trip():
    """Downgrade to the baseline and back up; end state is head again."""
    command.downgrade(alembic_config(), BASELINE_REVISION)
    assert set(inspect(engine).get_table_names()) == {"alembic_version", "users", "clients"}
    command.upgrade(alembic_config(), "head")
    assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())
