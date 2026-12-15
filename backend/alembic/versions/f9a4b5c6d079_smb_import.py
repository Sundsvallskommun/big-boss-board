"""Spara SMB-jobbets position och sammanvägda rapportvärden per rapporttyp."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f9a4b5c6d079"
down_revision = "e8f3a4b5c968"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "smb_import",
        sa.Column("typ", sa.String(20), primary_key=True),
        sa.Column("revision", sa.String(32), nullable=False),
        sa.Column("antal", sa.Integer(), nullable=False),
        sa.Column("fingeravtryck", sa.String(64), nullable=False),
        sa.Column("sista_namn", sa.String(255), nullable=False),
        sa.Column("klar", sa.Boolean(), nullable=False),
        sa.Column("urval", postgresql.JSONB(), nullable=False),
    )


def downgrade() -> None:
    # Återskapas från filytan. Publicerade mätvärden och kontrollarkivet berörs inte.
    op.drop_table("smb_import")
