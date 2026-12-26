"""remember what was sent through Gmail, and the answers to it"""
import sqlalchemy as sa
from alembic import op


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

NEW = (('gmail_thread', 100), ('gmail_reference', 500))


def upgrade():
    op.add_column('applications', sa.Column('sending_since', sa.DateTime(timezone=True), nullable=True))
    for name, length in NEW:
        op.add_column('applications', sa.Column(name, sa.String(length=length), nullable=False, server_default=''))
    with op.batch_alter_table('applications') as table:  # the default was only for the rows already there
        for name, length in NEW:
            table.alter_column(name, server_default=None, existing_type=sa.String(length=length), existing_nullable=False)
    op.create_table('replies',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('application_id', sa.Integer(), nullable=False),
    sa.Column('gmail_id', sa.String(length=100), nullable=False),
    sa.Column('gmail_thread', sa.String(length=100), nullable=False),
    sa.Column('gmail_reference', sa.String(length=500), nullable=False),
    sa.Column('sender', sa.String(length=300), nullable=False),
    sa.Column('subject', sa.String(length=600), nullable=False),
    sa.Column('excerpt', sa.Text(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('state', sa.String(length=20), nullable=False),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('gmail_id')
    )
    op.create_index(op.f('ix_replies_application_id'), 'replies', ['application_id'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_replies_application_id'), table_name='replies')
    op.drop_table('replies')
    with op.batch_alter_table('applications') as table:
        for name in ('gmail_reference', 'gmail_thread', 'sending_since'):
            table.drop_column(name)
