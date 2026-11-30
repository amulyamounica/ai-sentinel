from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None


def upgrade():
    op.create_table(
        "telemetry", sa.Column("id", sa.String, primary_key=True),
        sa.Column("time", sa.Float, nullable=False), sa.Column("application", sa.String, nullable=False),
        sa.Column("environment", sa.String, nullable=False), sa.Column("source", sa.String, nullable=False),
        sa.Column("kind", sa.String, nullable=False), sa.Column("trace_id", sa.String),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_index("ix_telemetry_time", "telemetry", ["time"])
    op.create_index("ix_telemetry_trace_id", "telemetry", ["trace_id"])
    op.create_table(
        "incidents", sa.Column("id", sa.String, primary_key=True),
        sa.Column("key", sa.String, nullable=False), sa.Column("opened", sa.Float, nullable=False),
        sa.Column("stage", sa.String, nullable=False), sa.Column("evidence", sa.JSON, nullable=False),
    )
    op.create_index("ix_incidents_key", "incidents", ["key"])
    op.create_index("ix_incidents_opened", "incidents", ["opened"])
    op.create_table(
        "audit", sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("time", sa.Float, nullable=False), sa.Column("incident_id", sa.String),
        sa.Column("action", sa.String, nullable=False), sa.Column("detail", sa.JSON, nullable=False),
    )
    op.create_index("ix_audit_incident_id", "audit", ["incident_id"])


def downgrade():
    for name in ("audit", "incidents", "telemetry"):
        op.drop_table(name)
