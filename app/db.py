"""SQLAlchemy 2.x payments model.

Single table is enough for the demo. In a real app this lives next to
your `orders` table and references it by FK on `reference`.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    DateTime,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    select,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .config import settings


class Base(DeclarativeBase):
    pass


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("invoice_id", name="ux_payments_invoice_id"),
        UniqueConstraint("reference", name="ux_payments_reference"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    reference: Mapped[str] = mapped_column(String(128), nullable=False)
    invoice_id: Mapped[str] = mapped_column(String(128), nullable=False)
    expected_amount_kop: Mapped[int] = mapped_column(Integer, nullable=False)
    paid_amount_kop: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="created")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now
    )


_engine = create_engine(settings.database_url, pool_pre_ping=True)


def init_db() -> None:
    Base.metadata.create_all(_engine)


def insert_payment(
    *, reference: str, invoice_id: str, expected_amount_kop: int
) -> None:
    """Idempotent insert. If the same reference already has a row, do nothing.
    This protects us from double-clicking customers and retried HTTP requests."""
    stmt = pg_insert(Payment).values(
        reference=reference,
        invoice_id=invoice_id,
        expected_amount_kop=expected_amount_kop,
        status="created",
    ).on_conflict_do_nothing(index_elements=["reference"])
    with Session(_engine) as s:
        s.execute(stmt)
        s.commit()


def get_payment_by_invoice(invoice_id: str) -> Payment | None:
    with Session(_engine) as s:
        return s.execute(
            select(Payment).where(Payment.invoice_id == invoice_id)
        ).scalar_one_or_none()


def update_payment_status(
    invoice_id: str, *, status: str, paid_amount_kop: int | None = None
) -> bool:
    """Returns True if this is the first time we see status=success for this
    invoice. Used by webhooks to decide whether to fulfil the order."""
    with Session(_engine) as s:
        row = s.execute(
            select(Payment).where(Payment.invoice_id == invoice_id)
        ).scalar_one_or_none()
        if row is None:
            return False
        was_success = row.status == "success"
        row.status = status
        if paid_amount_kop is not None:
            row.paid_amount_kop = paid_amount_kop
        s.commit()
        return status == "success" and not was_success
