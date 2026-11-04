import os
from datetime import datetime, timezone

from sqlalchemy import (Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text,
                        create_engine, event)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./data.db")
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
    pool_pre_ping=True,
)
if DATABASE_URL.startswith("sqlite"):
    # WAL + ожидание блокировки: фоновая проверка оплат и запросы пишут одновременно, без этого «database is locked»
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(conn, _):
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")


SessionLocal = sessionmaker(autoflush=False, bind=engine)
Base = declarative_base()


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, index=True)
    password_hash = Column(String(255))
    telegram_id = Column(String(64), unique=True, index=True)
    telegram_username = Column(String(255))
    is_admin = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=now)


class Site(Base):
    __tablename__ = "sites"
    id = Column(Integer, primary_key=True)
    domain = Column(String(255), unique=True, index=True, nullable=False)
    dr = Column(Integer, default=0)
    traffic = Column(Integer, default=0)
    country = Column(String(64), default="")
    language = Column(String(64), default="")
    category = Column(String(128), default="")
    is_active = Column(Boolean, default=True, nullable=False)
    removed_at = Column(DateTime)  # когда убран из каталога; None — в каталоге
    created_at = Column(DateTime, default=now)


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    status = Column(String(32), default="awaiting_payment", nullable=False)
    mode = Column(String(16), nullable=False)
    links_count = Column(Integer, nullable=False)
    price_per_link = Column(Float, nullable=False)
    total = Column(Numeric(12, 2), nullable=False)
    pay_amount = Column(Numeric(12, 3), nullable=False)
    tx_id = Column(String(128), unique=True)
    paid_at = Column(DateTime)
    admin_note = Column(Text, default="")
    created_at = Column(DateTime, default=now)
    user = relationship("User")
    items = relationship("OrderItem", order_by="OrderItem.id", cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "order_items"
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False, index=True)
    group_no = Column(Integer, nullable=False)
    site_id = Column(Integer, ForeignKey("sites.id"), nullable=False)
    acceptor = Column(String(2048), nullable=False)
    anchor = Column(String(512), nullable=False)
    date_from = Column(Date)
    date_to = Column(Date)
    status = Column(String(32), default="pending", nullable=False)
    placed_url = Column(String(2048), default="")
    site = relationship("Site")
