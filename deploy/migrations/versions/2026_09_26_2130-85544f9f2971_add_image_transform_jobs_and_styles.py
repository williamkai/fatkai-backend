"""add_image_transform_jobs_and_styles

建立圖片轉換 Job 與風格（ADR-0008、ADR-0009）。風格由管理員在後台管理，並寫入初始的
cartoon／illustration；Job 保存建立時的完整生成參數快照。

Revision ID: 85544f9f2971
Revises: 0d9248910655
Create Date: 2026-09-26 21:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "85544f9f2971"
down_revision: str | Sequence[str] | None = "0d9248910655"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MODULE_CODES_BEFORE = (
    "模組代碼 (EXERCISE_LIB, FOOD_LIB, BODY_METRIC, DIET_LOG, WORKOUT_LOG, FILES, NOTE, FINANCE, CHAT, DATE_INVITE)"
)
_MODULE_CODES_AFTER = (
    "模組代碼 (EXERCISE_LIB, FOOD_LIB, BODY_METRIC, DIET_LOG, WORKOUT_LOG, FILES, NOTE, FINANCE, CHAT, DATE_INVITE, "
    "IMAGE_TOON)"
)

# 原 workers/image_toon/presets.toml 的參數；seed 改為 null（每次隨機），讓同一張圖重送可得到不同結果
_FOOD_NEGATIVE_PROMPT = (
    "photo, realistic, photorealistic, blurry, lowres, text, watermark, deformed, "
    "character, person, girl, animal, face, eyes, garnish, toppings"
)
_FOOD_PROMPT = "anime style food, cel shading, clean lineart, vibrant colors, simple background"
_SEED_STYLES = [
    {
        "code": "cartoon",
        "name": "動畫風格",
        "description": "日系動畫的平塗色塊與乾淨線條",
        "sort_order": 10,
        "base_model": "toonyou_jp_98960.safetensors",
    },
    {
        "code": "illustration",
        "name": "插畫風格",
        "description": "暖色調、深色輪廓的精緻插畫",
        "sort_order": 20,
        "base_model": "counterfeit_v30_57618.safetensors",
    },
]


def _seed_styles() -> None:
    styles_table = sa.table(
        "image_transform_styles",
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("description", sa.String),
        sa.column("sort_order", sa.Integer),
        sa.column("params", postgresql.JSONB),
    )
    op.bulk_insert(
        styles_table,
        [
            {
                "code": style["code"],
                "name": style["name"],
                "description": style["description"],
                "sort_order": style["sort_order"],
                "params": {
                    "base_model": style["base_model"],
                    "loras": [],
                    "prompt": _FOOD_PROMPT,
                    "negative_prompt": _FOOD_NEGATIVE_PROMPT,
                    "strength": 0.35,
                    "steps": 20,
                    "guidance_scale": 8.0,
                    "size": 512,
                    "seed": None,
                    "clip_skip": 2,
                    "scheduler": "dpmpp_2m_karras",
                },
            }
            for style in _SEED_STYLES
        ],
    )


def upgrade() -> None:
    """Upgrade schema."""
    _create_styles_table()
    _seed_styles()
    _create_jobs_table()
    op.alter_column(
        "system_modules",
        "code",
        existing_type=sa.VARCHAR(length=50),
        comment=_MODULE_CODES_AFTER,
        existing_comment=_MODULE_CODES_BEFORE,
        existing_nullable=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column(
        "system_modules",
        "code",
        existing_type=sa.VARCHAR(length=50),
        comment=_MODULE_CODES_BEFORE,
        existing_comment=_MODULE_CODES_AFTER,
        existing_nullable=False,
    )
    op.drop_table("image_transform_jobs")
    op.drop_table("image_transform_styles")


def _create_styles_table() -> None:
    op.create_table(
        "image_transform_styles",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("code", sa.String(length=30), nullable=False, comment="風格代碼（建立後不可修改）"),
        sa.Column("name", sa.String(length=50), nullable=False, comment="顯示名稱"),
        sa.Column("description", sa.String(length=200), server_default="", nullable=False, comment="風格說明"),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False, comment="是否開放一般使用者選用"
        ),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False, comment="排序（小到大）"),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            comment="生成參數 (GenerationParams JSON；seed 為 null 代表每次隨機)",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="建立時間 (UTC)",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="最後更新時間 (UTC)",
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True, comment="刪除時間 (NULL 代表未刪除)"),
        sa.PrimaryKeyConstraint("id"),
        comment="圖片轉換風格表",
    )
    op.create_index(
        op.f("ix_image_transform_styles_created_at"), "image_transform_styles", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_image_transform_styles_deleted_at"), "image_transform_styles", ["deleted_at"], unique=False
    )
    op.create_index(
        "uq_image_transform_styles_code_active",
        "image_transform_styles",
        ["code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def _create_jobs_table() -> None:
    op.create_table(
        "image_transform_jobs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="建立者ID"),
        sa.Column(
            "source_file_id", sa.Integer(), nullable=True, comment="原圖檔案資源ID（檔案被 Admin 刪除時為 NULL）"
        ),
        sa.Column(
            "result_file_id",
            sa.Integer(),
            nullable=True,
            comment="結果圖檔案資源ID（尚未完成、失敗或檔案被刪除時為 NULL）",
        ),
        sa.Column(
            "style_id",
            sa.Integer(),
            nullable=True,
            comment="轉換風格ID（試跑為 NULL；風格為軟刪除，一般不會變成 NULL）",
        ),
        sa.Column(
            "is_trial",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="是否為管理員試跑（不屬於任何風格）",
        ),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            comment="建立時決定的完整生成參數快照（含實際 seed）；v2 之前的舊資料為 NULL",
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="pending",
            nullable=False,
            comment="Job 狀態 (pending/succeeded/failed)",
        ),
        sa.Column("error_message", sa.String(length=500), nullable=True, comment="失敗原因（僅 failed 時有值）"),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="worker 開始處理時間 (UTC)；尚未開始為 NULL，處理逾時由此起算",
        ),
        sa.Column(
            "completed_at", sa.DateTime(timezone=True), nullable=True, comment="完成時間 (UTC)；成功或失敗時寫入"
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="建立時間 (UTC)",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="最後更新時間 (UTC)",
        ),
        sa.ForeignKeyConstraint(["result_file_id"], ["file_resources.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_file_id"], ["file_resources.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["style_id"],
            ["image_transform_styles.id"],
            name="fk_image_transform_jobs_style_id_image_transform_styles",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        comment="圖片轉換 Job 表",
    )
    op.create_index(op.f("ix_image_transform_jobs_created_at"), "image_transform_jobs", ["created_at"], unique=False)
    op.create_index(
        op.f("ix_image_transform_jobs_result_file_id"), "image_transform_jobs", ["result_file_id"], unique=False
    )
    op.create_index(
        op.f("ix_image_transform_jobs_source_file_id"), "image_transform_jobs", ["source_file_id"], unique=False
    )
    op.create_index(op.f("ix_image_transform_jobs_style_id"), "image_transform_jobs", ["style_id"], unique=False)
    op.create_index(op.f("ix_image_transform_jobs_user_id"), "image_transform_jobs", ["user_id"], unique=False)
    op.create_index(
        "ix_image_transform_jobs_user_id_status", "image_transform_jobs", ["user_id", "status"], unique=False
    )
