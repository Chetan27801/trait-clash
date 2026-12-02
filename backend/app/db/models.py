from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base
from datetime import datetime
from sqlalchemy import (CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint,
                        Index, Text, UniqueConstraint, func, text, ForeignKey, Text)

class Franchise(Base):
    __tablename__ = "franchises"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(server_default="1")


class TraitDef(Base):
    __tablename__ = "trait_defs"

    franchise_id: Mapped[str] = mapped_column(Text, ForeignKey("franchises.id"), primary_key=True)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    label: Mapped[str] = mapped_column(Text)
    min_value: Mapped[int] = mapped_column(server_default="0")
    max_value: Mapped[int] = mapped_column(server_default="100")
    sort_order: Mapped[int]



class Card(Base):
    __tablename__ = "cards"
    __table_args__ = (
        CheckConstraint(
            "rarity IN ('common','uncommon','rare','epic','legendary')", name="rarity"
        ),
        UniqueConstraint("id", "franchise_id"),  # target for card_traits' composite FK
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    franchise_id: Mapped[str] = mapped_column(Text, ForeignKey("franchises.id"))
    name: Mapped[str] = mapped_column(Text)
    rarity: Mapped[str] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CardTrait(Base):
    __tablename__ = "card_traits"
    __table_args__ = (
        # this card exists AND belongs to this franchise
        ForeignKeyConstraint(
            ["card_id", "franchise_id"], ["cards.id", "cards.franchise_id"],
            ondelete="CASCADE",
        ),
        # this trait exists FOR this franchise
        ForeignKeyConstraint(
            ["franchise_id", "trait_key"], ["trait_defs.franchise_id", "trait_defs.key"]
        ),
        Index("ix_card_traits_key_value", "trait_key", text("value DESC")),
    )

    card_id: Mapped[str] = mapped_column(Text, primary_key=True)
    trait_key: Mapped[str] = mapped_column(Text, primary_key=True)
    franchise_id: Mapped[str] = mapped_column(Text)
    value: Mapped[int]


