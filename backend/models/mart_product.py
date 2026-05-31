from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.models.base import Base


class MartProduct(Base):
    """마트 실물 SKU — ingredient_master 패키지 단위·가격."""

    __tablename__ = "mart_products"

    product_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ingredient_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("ingredient_master.ingredient_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    market_name: Mapped[str] = mapped_column(String(256), nullable=False)
    sales_price: Mapped[int] = mapped_column(Integer, nullable=False)
    package_qty: Mapped[float] = mapped_column(Float, nullable=False)
    package_unit: Mapped[str] = mapped_column(String(16), nullable=False)
