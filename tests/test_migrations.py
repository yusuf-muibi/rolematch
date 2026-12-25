"""The step that changes stored jobs, run on a database that already holds some."""
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app import db

ROOT = Path(__file__).parent.parent


def test_stored_data_scientist_jobs_get_their_own_role(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/old.db")
    monkeypatch.setattr(db, "get_engine", lambda: engine)
    config = Config(ROOT / "alembic.ini")
    config.set_main_option("script_location", str(ROOT / "migrations"))

    def roles():
        with engine.connect() as connection:
            return dict(connection.execute(text("SELECT title, role FROM jobs")).all())

    command.upgrade(config, "0002")
    old = {"Senior Data-Scientist (NLP)": "ai_engineer", "AI Engineer / Data Scientist": "ai_engineer",
           "AI Engineer": "ai_engineer", "Data Analyst": "data_analyst"}
    with engine.begin() as connection:
        for title, role in old.items():
            connection.execute(text(
                "INSERT INTO jobs (fingerprint, title, company, role, reach, reach_reason, location, salary, description,"
                " first_seen_at, last_seen_at) VALUES (:t, :t, 'Example', :r, 'open', '', '', '', '',"
                " '2026-12-01', '2026-12-01')"), {"t": title, "r": role})
    command.upgrade(config, "head")
    assert roles() == {**old, "Senior Data-Scientist (NLP)": "data_scientist"}
    command.downgrade(config, "0002")
    assert roles() == old
    engine.dispose()
