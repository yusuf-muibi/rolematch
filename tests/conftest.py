import os
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import models  # noqa: F401
from app.db import Base

# Today at noon. With a fixed date, the invented jobs would expire and the tests would fail one day.
NOW = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)


@pytest.fixture
def engine(tmp_path):
    # Never DATABASE_URL: these tests empty the database they are given.
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        engine = create_engine(url)
    else:
        # autocommit=False makes SQLite roll back properly, as PostgreSQL does.
        engine = create_engine(f"sqlite:///{tmp_path}/test.db", connect_args={"autocommit": False})
    with engine.begin() as connection:
        Base.metadata.create_all(connection)
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as session:
        yield session
