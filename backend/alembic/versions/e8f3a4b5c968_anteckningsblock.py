"""Ett löpande anteckningsblock per verksamhet och kort, med bilagor."""

from alembic import op
import sqlalchemy as sa

revision = "e8f3a4b5c968"
down_revision = "d7e2f3a4b857"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "anteckningsblock",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.Integer(),
            sa.ForeignKey("organisation.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "kpi_area_id",
            sa.Integer(),
            sa.ForeignKey("kpi_area.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "skapad_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("uppdaterad_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("organisation_id", "kpi_area_id", name="uq_anteckningsblock_kort"),
    )
    op.create_table(
        "anteckning_fil",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "anteckningsblock_id",
            sa.Integer(),
            sa.ForeignKey("anteckningsblock.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("filnamn", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(160), nullable=False),
        sa.Column("storlek", sa.Integer(), nullable=False),
        sa.Column("lagringsnamn", sa.String(64), unique=True, nullable=False),
        sa.Column(
            "skapad_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_anteckning_fil_anteckningsblock_id", "anteckning_fil", ["anteckningsblock_id"]
    )


def downgrade() -> None:
    # Äldre appversioner fungerar med tabellerna kvar. Radera aldrig sparade anteckningar.
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM anteckningsblock)")):
        raise RuntimeError("Exportera anteckningar och bilagor före borttagning.")
    op.drop_table("anteckning_fil")
    op.drop_table("anteckningsblock")
