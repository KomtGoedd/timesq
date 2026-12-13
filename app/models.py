"""Database models. Money is stored as integer cents; properties expose Decimals."""
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db, login_manager
from .utils import cents_to_decimal

ROLE_CUSTOMER = "klant"
ROLE_ADMIN = "admin"

ORDER_STATUSES = ["Ontvangen", "In behandeling", "Verzonden"]

# US-23: after 5 wrong passwords or codes the account is locked for 15 minutes.
MAX_LOGIN_ATTEMPTS = 5
LOCK_MINUTES = 15


@dataclass(frozen=True)
class Category:
    slug: str
    label: str
    short: str
    tagline: str
    image: str


CATEGORIES = [
    Category("klassiek", "Klassieke horloges", "klassiek", "Analoog, automatisch en quartz", "img/categories/klassiek.svg"),
    Category("smartwatch", "Smartwatches & trackers", "smartwatches", "Slim, sportief en altijd verbonden", "img/categories/smartwatch.svg"),
    Category("accessoire", "Accessoires", "accessoires", "Bandjes, opladers en opbergdozen", "img/categories/accessoire.svg"),
]
CATEGORY_BY_SLUG = {c.slug: c for c in CATEGORIES}


def _utcnow():
    return datetime.now(timezone.utc)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default=ROLE_CUSTOMER)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)
    # Two-factor authentication and lockout (US-23).
    totp_secret = db.Column(db.String(64), nullable=True)
    failed_logins = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime(timezone=True), nullable=True)

    orders = db.relationship("Order", back_populates="user", order_by="Order.created_at.desc()")
    devices = db.relationship("Device", back_populates="owner", order_by="Device.registered_at")
    tickets = db.relationship("SupportTicket", back_populates="user", order_by="SupportTicket.created_at.desc()")
    notifications = db.relationship(
        "Notification", back_populates="user", order_by="Notification.created_at.desc()", cascade="all, delete-orphan"
    )
    consents = db.relationship("Consent", back_populates="user", cascade="all, delete-orphan")
    contact_requests = db.relationship("ContactRequest", back_populates="user", cascade="all, delete-orphan")

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    @property
    def first_name(self) -> str:
        return self.name.split()[0] if self.name else ""

    def has_consent(self, purpose: str) -> bool:
        return any(c.purpose == purpose and c.granted for c in self.consents)

    @property
    def unread_count(self) -> int:
        return sum(1 for n in self.notifications if not n.read)

    # --- 2FA and lockout (US-23) ---------------------------------------------
    @property
    def two_factor_enabled(self) -> bool:
        return bool(self.totp_secret)

    def _locked_until_utc(self):
        if self.locked_until is None:
            return None
        # SQLite gives back naive datetimes; they are stored in UTC.
        return self.locked_until if self.locked_until.tzinfo else self.locked_until.replace(tzinfo=timezone.utc)

    def lock_minutes_left(self, now=None) -> int:
        """Minutes until the account is unlocked; 0 when it is not locked."""
        until = self._locked_until_utc()
        now = now or _utcnow()
        if until is None or until <= now:
            return 0
        return math.ceil((until - now).total_seconds() / 60)

    def register_failed_login(self, now=None) -> bool:
        """Count a wrong password or code. Returns True when the account is now locked."""
        self.failed_logins = (self.failed_logins or 0) + 1
        if self.failed_logins >= MAX_LOGIN_ATTEMPTS:
            self.failed_logins = 0
            self.locked_until = (now or _utcnow()) + timedelta(minutes=LOCK_MINUTES)
            return True
        return False

    def reset_failed_logins(self) -> None:
        self.failed_logins = 0
        self.locked_until = None


@login_manager.user_loader
def load_user(user_id: str):
    return db.session.get(User, int(user_id))


class Product(db.Model):
    __tablename__ = "products"
    __table_args__ = (
        db.CheckConstraint("price_cents >= 0", name="ck_product_price_positive"),
        db.CheckConstraint("stock >= 0", name="ck_product_stock_positive"),
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    price_cents = db.Column(db.Integer, nullable=False)
    stock = db.Column(db.Integer, nullable=False, default=0)
    category = db.Column(db.String(30), nullable=False, index=True)
    image_url = db.Column(db.String(500), nullable=False, default="")
    featured = db.Column(db.Boolean, nullable=False, default=False)
    # Products that appear in orders are hidden instead of deleted (keeps order history intact).
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)

    @property
    def price(self):
        return cents_to_decimal(self.price_cents)

    @property
    def in_stock(self) -> bool:
        return self.stock > 0

    @property
    def category_label(self) -> str:
        category = CATEGORY_BY_SLUG.get(self.category)
        return category.label if category else self.category


class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)
    status = db.Column(db.String(30), nullable=False, default=ORDER_STATUSES[0])
    subtotal_cents = db.Column(db.Integer, nullable=False)
    shipping_cents = db.Column(db.Integer, nullable=False)
    total_cents = db.Column(db.Integer, nullable=False)
    # Shipping address, stored per order so later profile changes don't alter history.
    shipping_name = db.Column(db.String(120), nullable=False)
    shipping_street = db.Column(db.String(200), nullable=False)
    shipping_postal_code = db.Column(db.String(10), nullable=False)
    shipping_city = db.Column(db.String(100), nullable=False)

    user = db.relationship("User", back_populates="orders")
    items = db.relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")

    @property
    def number(self) -> str:
        """Human-friendly order number, e.g. TS-2026-00042."""
        return f"TS-{self.created_at.year}-{self.id:05d}"

    @property
    def subtotal(self):
        return cents_to_decimal(self.subtotal_cents)

    @property
    def shipping(self):
        return cents_to_decimal(self.shipping_cents)

    @property
    def total(self):
        return cents_to_decimal(self.total_cents)


class OrderItem(db.Model):
    __tablename__ = "order_items"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    product_name = db.Column(db.String(150), nullable=False)  # snapshot at time of order
    quantity = db.Column(db.Integer, nullable=False)
    unit_price_cents = db.Column(db.Integer, nullable=False)  # price at time of order

    order = db.relationship("Order", back_populates="items")
    product = db.relationship("Product")

    @property
    def unit_price(self):
        return cents_to_decimal(self.unit_price_cents)

    @property
    def line_total(self):
        return cents_to_decimal(self.unit_price_cents * self.quantity)


# =========================================================================== #
# After-sales (devices, support, notifications, privacy)
# =========================================================================== #
WARRANTY_YEARS = 2

REGISTRATION_METHODS = {
    "qr": "QR-code",
    "bluetooth": "Bluetooth/NFC",
    "handmatig": "Serienummer",
}


class Device(db.Model):
    """A physical wearable sold by Time Square (an ERP record).

    owner_id is empty until a customer registers the device in the app. The
    telemetry columns stand in for the status the wearable reports over Bluetooth.
    """

    __tablename__ = "devices"

    id = db.Column(db.Integer, primary_key=True)
    serial = db.Column(db.String(40), unique=True, nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    purchase_date = db.Column(db.Date, nullable=False)
    software_version = db.Column(db.String(20), nullable=False, default="3.3")
    battery_level = db.Column(db.Integer, nullable=False, default=100)  # charge now, %
    battery_health = db.Column(db.Integer, nullable=False, default=100)  # capacity vs new, %
    sensors_ok = db.Column(db.Boolean, nullable=False, default=True)
    charge_cycles = db.Column(db.Integer, nullable=False, default=0)
    nearby = db.Column(db.Boolean, nullable=False, default=False)  # simulated Bluetooth/NFC discovery
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    registration_method = db.Column(db.String(20), nullable=True)
    registered_at = db.Column(db.DateTime(timezone=True), nullable=True)

    product = db.relationship("Product")
    owner = db.relationship("User", back_populates="devices")
    tickets = db.relationship("SupportTicket", back_populates="device", order_by="SupportTicket.created_at.desc()")

    @property
    def name(self) -> str:
        return self.product.name

    @property
    def warranty_until(self):
        try:
            return self.purchase_date.replace(year=self.purchase_date.year + WARRANTY_YEARS)
        except ValueError:  # 29 February
            return self.purchase_date.replace(year=self.purchase_date.year + WARRANTY_YEARS, day=28)

    @property
    def under_warranty(self) -> bool:
        from datetime import date

        return date.today() <= self.warranty_until

    @property
    def registration_label(self) -> str:
        return REGISTRATION_METHODS.get(self.registration_method or "", "")


TICKET_TYPES = ["Garantie", "Reparatie", "Technisch", "Inruil"]
TICKET_STATUSES = ["Ontvangen", "Beoordeling", "Reparatie", "Verzending", "Afgerond"]
TRADE_IN_STATUSES = ["Ontvangen", "Beoordeling", "Afgerond"]
PROBLEM_CATEGORIES = ["Batterij", "Verbinding", "Sensor", "Synchronisatie", "Anders"]


class SupportTicket(db.Model):
    __tablename__ = "support_tickets"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    device_id = db.Column(db.Integer, db.ForeignKey("devices.id"), nullable=False, index=True)
    type = db.Column(db.String(20), nullable=False)
    category = db.Column(db.String(30), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    diagnosis = db.Column(db.Text, nullable=False, default="")
    status = db.Column(db.String(20), nullable=False, default=TICKET_STATUSES[0])
    trade_in_value_cents = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)

    user = db.relationship("User", back_populates="tickets")
    device = db.relationship("Device", back_populates="tickets")
    updates = db.relationship(
        "TicketUpdate", back_populates="ticket", order_by="TicketUpdate.created_at", cascade="all, delete-orphan"
    )
    attachments = db.relationship("Attachment", back_populates="ticket", cascade="all, delete-orphan")

    @property
    def number(self) -> str:
        prefix = "IR" if self.type == "Inruil" else "RP"
        return f"{prefix}-{20400 + self.id}"

    @property
    def statuses(self) -> list[str]:
        return TRADE_IN_STATUSES if self.type == "Inruil" else TICKET_STATUSES

    @property
    def is_open(self) -> bool:
        return self.status != "Afgerond"

    @property
    def expected_done(self):
        from datetime import timedelta

        created = self.created_at
        return (created + timedelta(days=5 if self.type == "Inruil" else 14)).date()

    @property
    def trade_in_value(self):
        return cents_to_decimal(self.trade_in_value_cents or 0)


class TicketUpdate(db.Model):
    """A step in the ticket history: a status change and/or a message."""

    __tablename__ = "ticket_updates"

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("support_tickets.id"), nullable=False, index=True)
    status = db.Column(db.String(20), nullable=True)
    note = db.Column(db.Text, nullable=False, default="")
    author = db.Column(db.String(20), nullable=False, default="service")  # "klant" or "service"
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)

    ticket = db.relationship("SupportTicket", back_populates="updates")


class Attachment(db.Model):
    __tablename__ = "attachments"

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("support_tickets.id"), nullable=False, index=True)
    stored_name = db.Column(db.String(80), nullable=False)
    original_name = db.Column(db.String(200), nullable=False)
    kind = db.Column(db.String(20), nullable=False)  # foto, video, logbestand

    ticket = db.relationship("SupportTicket", back_populates="attachments")


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    kind = db.Column(db.String(30), nullable=False)  # update, batterij, ticket, apparaat, aanbieding, account
    text = db.Column(db.String(300), nullable=False)
    link = db.Column(db.String(300), nullable=False, default="")
    # Prevents the same automatic notice twice, e.g. "update:7:3.3".
    dedupe_key = db.Column(db.String(80), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)
    read = db.Column(db.Boolean, nullable=False, default=False)

    user = db.relationship("User", back_populates="notifications")


CONSENT_PURPOSES = {
    "personalisatie": ("Personalisatie", "Aanbevelingen op basis van je apparaten en gebruik."),
    "analyse": ("Geanonimiseerde analyse", "Anonieme gebruiksdata voor productverbetering (BI)."),
    "marketing": ("Marketing", "Aanbiedingen en nieuws per e-mail en melding."),
    "community": ("Delen in community", "Je naam en badges zichtbaar voor andere gebruikers."),
    "gezondheid": ("Koppeling gezondheidsplatformen", "Synchronisatie met Apple Health, Health Connect of Strava."),
}


class Consent(db.Model):
    __tablename__ = "consents"
    __table_args__ = (db.UniqueConstraint("user_id", "purpose", name="uq_consent_user_purpose"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    purpose = db.Column(db.String(30), nullable=False)
    granted = db.Column(db.Boolean, nullable=False, default=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)

    user = db.relationship("User", back_populates="consents")


class ContactRequest(db.Model):
    """'Talk to a person': a live-chat or call-back request with the chat as context."""

    __tablename__ = "contact_requests"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    channel = db.Column(db.String(20), nullable=False)  # "Terugbellen" or "Live chat"
    phone = db.Column(db.String(30), nullable=False, default="")
    message = db.Column(db.Text, nullable=False, default="")
    chat_context = db.Column(db.Text, nullable=False, default="")
    handled = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)

    user = db.relationship("User", back_populates="contact_requests")


class SelfServiceEvent(db.Model):
    """Counts problems solved without a ticket (input for the BI report)."""

    __tablename__ = "selfservice_events"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    source = db.Column(db.String(20), nullable=False)  # "diagnose" or "chatbot"
    detail = db.Column(db.String(200), nullable=False, default="")
    helpful = db.Column(db.Boolean, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)


class ArticleFeedback(db.Model):
    """'Was this article helpful?' per customer and article (US-35)."""

    __tablename__ = "article_feedback"
    __table_args__ = (db.UniqueConstraint("user_id", "article_slug", name="uq_feedback_user_article"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    article_slug = db.Column(db.String(80), nullable=False, index=True)
    helpful = db.Column(db.Boolean, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)
