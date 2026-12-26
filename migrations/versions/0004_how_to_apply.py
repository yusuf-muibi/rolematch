"""remember how each advert wants to be answered, and who an application goes to"""
import sqlalchemy as sa
from alembic import op


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('jobs', sa.Column('apply_text', sa.Text(), nullable=True))
    for name in ('send_to', 'copy_to'):
        op.add_column('applications', sa.Column(name, sa.String(length=600), nullable=False, server_default=''))
    with op.batch_alter_table('applications') as table:  # the default was only for the rows already there
        for name in ('send_to', 'copy_to'):
            table.alter_column(name, server_default=None, existing_type=sa.String(length=600), existing_nullable=False)


def downgrade():
    with op.batch_alter_table('applications') as table:
        table.drop_column('copy_to')
        table.drop_column('send_to')
    with op.batch_alter_table('jobs') as table:
        table.drop_column('apply_text')
