import os
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    UniqueConstraint,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./data.db")
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
    pool_pre_ping=True,
    hide_parameters=True,
)
if DATABASE_URL.startswith("sqlite"):
    # WAL + ожидание блокировки: фоновая проверка оплат и запросы пишут одновременно, без этого «database is locked»
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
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
    display_name = Column(String(255))
    last_login = Column(DateTime)
    avatar_data = Column(Text)
    avatar_updated = Column(DateTime)
    reminders = Column(Boolean, default=False)
    theme = Column(String(8))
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
    wallet = Column(String(64))
    network = Column(String(16))
    contract = Column(String(64))
    client_comment = Column(Text)
    unit_price = Column(Numeric(12, 2))
    allocation = Column(String(1))
    auto_seed = Column(String(32))
    parameters = Column(JSON)
    auto_whole = Column(Boolean, default=False)
    discount = Column(Numeric(12, 2))
    cart_version = Column(Integer)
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
    client_domain = Column(String(255))
    quoted_cost = Column(Numeric(14, 4))
    original_domain = Column(String(255))
    replaced_at = Column(DateTime)
    scheduled_date = Column(Date)
    date_from = Column(Date)
    date_to = Column(Date)
    status = Column(String(32), default="pending", nullable=False)
    placed_url = Column(String(2048), default="")
    site = relationship("Site")


class LoginSession(Base):
    __tablename__ = "sessions"
    token_hash = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=now)
    last_active = Column(DateTime, default=now)
    expires_at = Column(DateTime, nullable=False)
    revoked_at = Column(DateTime)


class Challenge(Base):
    __tablename__ = "login_challenges"
    token_hash = Column(String(64), primary_key=True)
    browser_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(DateTime, nullable=False)
    telegram_id = Column(String(64))
    username = Column(String(255))
    display_name = Column(String(255))
    state = Column(String(16), nullable=False)


class Submission(Base):
    __tablename__ = "payment_submissions"
    order_id = Column(Integer, ForeignKey("orders.id"), primary_key=True)
    tx_hash = Column(String(64), primary_key=True)
    result = Column(String(32), nullable=False)
    active = Column(Boolean, nullable=False)
    submitted_at = Column(DateTime, default=now)
    checked_at = Column(DateTime)


class Audit(Base):
    __tablename__ = "audit_events"
    id = Column(String(36), primary_key=True)
    actor = Column(Integer, ForeignKey("users.id"))
    action = Column(String(64))
    target = Column(String(128))
    detail = Column(Text)
    created_at = Column(DateTime, default=now)


def audit(db, actor, action, target, detail=""):
    import uuid

    db.add(Audit(id=str(uuid.uuid4()), actor=actor, action=action, target=str(target), detail=detail))


class Supplier(Base):
    __tablename__ = "suppliers"
    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    contact = Column(String(255))
    note = Column(Text)
    priority = Column(Integer, default=0, nullable=False)
    active = Column(Boolean, default=True, nullable=False)


class Offer(Base):
    __tablename__ = "supplier_offers"
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), primary_key=True)
    site_id = Column(Integer, ForeignKey("sites.id"), primary_key=True, index=True)
    price = Column(Numeric(14, 4), nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    updated_at = Column(DateTime, default=now, onupdate=now)


class Cart(Base):
    __tablename__ = "carts"
    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True, autoincrement=False)
    version = Column(Integer, nullable=False, default=0)
    last_interaction = Column(DateTime)
    content = Column(JSON, nullable=False)
    updated_at = Column(DateTime, default=now)


class Batch(Base):
    __tablename__ = "supplier_batches"
    id = Column(String(36), primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False)
    algorithm = Column(String(1), nullable=False)
    title = Column(String(128), nullable=False)
    file_number = Column(Integer)
    folder = Column(String(7), nullable=False)
    __table_args__ = (UniqueConstraint("folder", "title"),)
    plan_cost = Column(Numeric(16, 4))
    sheet_id = Column(Integer)
    structure = Column(JSON)
    create_attempted = Column(Boolean, default=False)
    initialized = Column(Boolean, default=False)
    file_id = Column(String(200))
    sheet_state = Column(String(32), default="queued")
    synced_at = Column(DateTime)
    handed_at = Column(DateTime)
    payout_hash = Column(String(64))
    payout_amount = Column(Numeric(16, 4))
    payout_at = Column(DateTime)
    payout_comment = Column(Text)
    created_at = Column(DateTime, default=now)


class Assignment(Base):
    __tablename__ = "assignments"
    item_id = Column(Integer, ForeignKey("order_items.id"), primary_key=True, autoincrement=False)
    batch_id = Column(String(36), ForeignKey("supplier_batches.id"), nullable=False, index=True)
    cost = Column(Numeric(14, 4), nullable=False)
    row_key = Column(String(40), unique=True)
    original = Column(JSON, nullable=False)
    observed = Column(JSON)
    approved_domain = Column(String(255))
    row_no = Column(Integer)
    disputed = Column(Boolean, default=False)
    agreed_date = Column(Date)
    status_review = Column(Boolean, default=False)
    reported_at = Column(DateTime)


class Project(Base):
    __tablename__ = "projects"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    anchors = Column(JSON, nullable=False)


class Integration(Base):
    __tablename__ = "integrations"
    key = Column(String(32), primary_key=True)
    encrypted_token = Column(Text)
    state_hash = Column(String(64))
    state_session = Column(String(64))
    state_expires = Column(DateTime)


class Job(Base):
    __tablename__ = "outbox_jobs"
    key = Column(String(180), primary_key=True)
    kind = Column(String(32), nullable=False, index=True)
    payload = Column(JSON, nullable=False)
    due = Column(DateTime, nullable=False, index=True)
    state = Column(String(16), nullable=False, default="queued")
    attempts = Column(Integer, default=0, nullable=False)
    error = Column(String(64))


class PromoCode(Base):
    __tablename__ = "promo_codes"
    code = Column(String(64), primary_key=True)
    active = Column(Boolean, default=False, nullable=False)
    expires_at = Column(DateTime)
    max_uses = Column(Integer, nullable=False)
    percentage = Column(Boolean, default=False)
    value = Column(Numeric(12, 2), nullable=False)
    cap = Column(Numeric(12, 2))


class Redemption(Base):
    __tablename__ = "promo_redemptions"
    code = Column(String(64), ForeignKey("promo_codes.code"), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"), unique=True, nullable=False)


class AssignmentHistory(Base):
    __tablename__ = "assignment_history"
    row_key = Column(String(40), primary_key=True)
    item_id = Column(Integer, ForeignKey("order_items.id"), nullable=False)
    batch_id = Column(String(36), ForeignKey("supplier_batches.id"), nullable=False)
    original = Column(JSON, nullable=False)
    observed = Column(JSON)
    row_no = Column(Integer, nullable=False)
    cost = Column(Numeric(14, 4), nullable=False)
    incurred = Column(Numeric(14, 4), nullable=False)
    reason = Column(Text, nullable=False)
    archived_at = Column(DateTime, default=now)


class PayoutTransfer(Base):
    __tablename__ = "payout_transfers"
    tx_hash = Column(String(64), primary_key=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False)
    transfer_total = Column(Numeric(16, 4))


class IncomingReceipt(Base):
    __tablename__ = "incoming_receipts"
    tx_hash = Column(String(128), primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"), unique=True)
