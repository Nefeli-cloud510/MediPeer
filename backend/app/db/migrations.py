from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


COMPAT_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "analysis_runs": [
        ("review_mode", "VARCHAR(40) DEFAULT 'joint_review'"),
    ],
    "review_actions": [
        ("supplement_id", "VARCHAR(32)"),
        ("suggested_text", "TEXT"),
    ],
    "draft_versions": [
        ("reason", "VARCHAR(240) DEFAULT '保存草稿'"),
        ("case_version_id", "VARCHAR(32)"),
        ("source_run_id", "VARCHAR(32)"),
    ],
    "findings": [
        ("problem_type", "VARCHAR(80)"),
        ("severity", "VARCHAR(20) DEFAULT 'info'"),
        ("candidate_text", "TEXT"),
        ("candidate_edit_type", "VARCHAR(40) DEFAULT 'manual'"),
        ("locator_json", "TEXT"),
        ("peer_note", "TEXT"),
    ],
    "supplements": [
        ("finding_id", "VARCHAR(32)"),
        ("speaker_name", "VARCHAR(120) DEFAULT '患者'"),
        ("source_time", "VARCHAR(80)"),
        ("source_nature", "VARCHAR(80) DEFAULT '患者补充材料'"),
        ("uploader_name", "VARCHAR(120) DEFAULT ''"),
        ("original_author", "VARCHAR(120) DEFAULT ''"),
        ("attachment_status", "VARCHAR(40) DEFAULT 'confirmed'"),
        ("file_name", "VARCHAR(240)"),
        ("file_path", "VARCHAR(500)"),
        ("mime_type", "VARCHAR(120)"),
        ("file_size", "INTEGER DEFAULT 0"),
        ("file_hash", "VARCHAR(64)"),
        ("derived_text", "TEXT"),
        ("parse_status", "VARCHAR(40) DEFAULT 'none'"),
        ("is_attachment", "BOOLEAN DEFAULT 0"),
    ],
    "model_calls": [
        ("prompt_version", "VARCHAR(120)"),
        ("generation_config", "TEXT"),
        ("prompt_text", "TEXT"),
        ("output_text", "TEXT"),
    ],
    "draft_generation_runs": [
        ("prompt_version", "VARCHAR(120) DEFAULT ''"),
    ],
}


def ensure_compat_columns(engine: Engine) -> None:
    """Add columns introduced by newer code to databases created by older code."""
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table_name, columns in COMPAT_COLUMNS.items():
            if table_name not in existing_tables:
                continue
            existing = {
                column["name"] for column in inspector.get_columns(table_name)
            }
            for column_name, ddl in columns:
                if column_name not in existing:
                    conn.execute(
                        text(
                            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {ddl}"
                        )
                    )
