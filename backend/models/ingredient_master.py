from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from backend.models.base import Base


class IngredientMaster(Base):
    """표준 식재료 마스터 (1차 마이그레이션)."""

    __tablename__ = "ingredient_master"

    ingredient_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    standard_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_type: Mapped[str] = mapped_column(String(16), nullable=False)
    canonical_unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
