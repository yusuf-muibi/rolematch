"""give stored data scientist jobs their own role

Before this, they were stored as ai_engineer and compared with years of AI engineering."""
import re

import sqlalchemy as sa
from alembic import op


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

jobs = sa.table('jobs', sa.column('id', sa.Integer), sa.column('title', sa.String), sa.column('role', sa.String))

# A copy of the rule in app/roles.py as it was on this day, so later changes there cannot alter this step.
DATA_SCIENCE = re.compile(
    r"^(?!.*\b(ai|ml|llm|nlp|machine learning|deep learning|mlops) (engineer|developer|architect)\b)"
    r".*\bdata (scientist|science (engineer|specialist|developer))\b")


def upgrade():
    connection = op.get_bind()
    rows = connection.execute(sa.select(jobs.c.id, jobs.c.title).where(jobs.c.role == 'ai_engineer')).all()
    for number, title in rows:
        text = re.sub(r"\s+", " ", re.sub(r"[/\-–—_.()|]+", " ", title.lower()))
        if DATA_SCIENCE.search(text):
            connection.execute(jobs.update().where(jobs.c.id == number).values(role='data_scientist'))


def downgrade():
    op.get_bind().execute(jobs.update().where(jobs.c.role == 'data_scientist').values(role='ai_engineer'))
