import os
import datetime as dt
from sqlalchemy import create_engine, String, Integer, Float, Text, ForeignKey, DateTime, JSON
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

url = os.getenv("DATABASE_URL") or "sqlite:///./quotes.db"
if url.startswith("postgres://"):
    url = url.replace("postgres://", "postgresql://", 1)

engine = create_engine(
    url,
    pool_pre_ping=True,
    connect_args={"check_same_thread": False} if url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def now():
    return dt.datetime.utcnow()


class Base(DeclarativeBase):
    pass


class Proposal(Base):
    __tablename__ = "proposals"
    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    client_name: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(300))
    intro: Mapped[str] = mapped_column(Text, default="")
    terms: Mapped[str] = mapped_column(Text, default="")
    valid_until: Mapped[dt.date] = mapped_column()
    # new -> viewed -> accepted / declined
    status: Mapped[str] = mapped_column(String(20), default="new")
    signed_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    decline_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    accepted_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    items: Mapped[list["Item"]] = relationship(
        cascade="all, delete-orphan", order_by="Item.position", lazy="selectin"
    )
    events: Mapped[list["Event"]] = relationship(
        cascade="all, delete-orphan", order_by="Event.at", lazy="selectin"
    )

    @property
    def total_paise(self) -> int:
        return sum(i.line_total_paise for i in self.items)


class Item(Base):
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    phase: Mapped[str] = mapped_column(String(200), default="Work")
    description: Mapped[str] = mapped_column(String(500))
    quantity: Mapped[float] = mapped_column(Float, default=1)
    unit_price_paise: Mapped[int] = mapped_column(Integer, default=0)

    @property
    def line_total_paise(self) -> int:
        return round(self.quantity * self.unit_price_paise)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id"))
    type: Mapped[str] = mapped_column(String(30))  # created / edited / viewed / accepted / declined
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)


def init_db():
    Base.metadata.create_all(engine)
