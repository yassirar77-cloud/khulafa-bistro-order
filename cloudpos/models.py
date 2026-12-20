"""Tables. Every row below Business belongs to one outlet (restaurant branch);
every query filters by outlet_id, so one restaurant can never see another's data."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base, now

PK = lambda: mapped_column(Integer, primary_key=True, autoincrement=True)  # noqa: E731
OUTLET = lambda: mapped_column(ForeignKey("cp_outlet.id"), index=True)  # noqa: E731


class Business(Base):
    """One client of MejaPOS (a restaurant company). The plan fields are kept by the MejaPOS owner in the Owner console."""
    __tablename__ = "cp_business"
    id: Mapped[int] = PK()
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    status: Mapped[str] = mapped_column(String(12), default="active")          # active | suspended
    plan: Mapped[str] = mapped_column(String(60), default="")
    monthly_fee: Mapped[int] = mapped_column(Integer, default=0)               # sen
    max_outlets: Mapped[int | None] = mapped_column(Integer, nullable=True)    # None = no limit
    paid_until: Mapped[str] = mapped_column(String(10), default="")           # YYYY-MM-DD
    phone: Mapped[str] = mapped_column(String(40), default="")
    note: Mapped[str] = mapped_column(String(500), default="")


class PlatformSetting(Base):
    """Settings of the whole MejaPOS service (not of one client), e.g. whether anyone may sign up."""
    __tablename__ = "cp_platform_setting"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(String(500), default="")


class Outlet(Base):
    __tablename__ = "cp_outlet"
    id: Mapped[int] = PK()
    business_id: Mapped[int] = mapped_column(ForeignKey("cp_business.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(12), unique=True)       # staff type this at the till
    currency: Mapped[str] = mapped_column(String(6), default="MYR")
    tz_offset_min: Mapped[int] = mapped_column(Integer, default=480)  # Malaysia = UTC+8
    address: Mapped[str] = mapped_column(Text, default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    api_key_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    api_key_hint: Mapped[str] = mapped_column(String(12), default="")
    bill_seq: Mapped[int] = mapped_column(Integer, default=0)
    kot_seq: Mapped[int] = mapped_column(Integer, default=0)
    shift_seq: Mapped[int] = mapped_column(Integer, default=0)
    menu_version: Mapped[int] = mapped_column(Integer, default=1)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class User(Base):
    """Owner / manager who signs in to the cloud dashboard with e-mail + password."""
    __tablename__ = "cp_user"
    id: Mapped[int] = PK()
    business_id: Mapped[int] = mapped_column(ForeignKey("cp_business.id"), index=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(200))
    must_change: Mapped[bool] = mapped_column(Boolean, default=False)          # signed in with a password the supplier gave
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Role(Base):
    __tablename__ = "cp_role"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(60))
    rights: Mapped[list] = mapped_column(JSON, default=list)


class Staff(Base):
    """Cashier / waiter who signs in at the till with a PIN."""
    __tablename__ = "cp_staff"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(80))
    pin_hash: Mapped[str] = mapped_column(String(200))
    pin_lookup: Mapped[str] = mapped_column(String(64), index=True)   # keyed hash, to find staff by PIN
    role_id: Mapped[int | None] = mapped_column(ForeignKey("cp_role.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    role: Mapped[Role | None] = relationship()


class AuthToken(Base):
    __tablename__ = "cp_token"
    id: Mapped[int] = PK()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(10))                      # user | staff | claude | support
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staff_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outlet_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Tax(Base):
    __tablename__ = "cp_tax"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(60))
    rate_bp: Mapped[int] = mapped_column(Integer, default=0)           # 600 = 6.00 %
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Printer(Base):
    __tablename__ = "cp_printer"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(60))
    conn: Mapped[str] = mapped_column(String(12), default="lan")       # lan | bluetooth
    host: Mapped[str] = mapped_column(String(80), default="")
    port: Mapped[int] = mapped_column(Integer, default=9100)
    bt_mac: Mapped[str] = mapped_column(String(20), default="")
    paper_mm: Mapped[int] = mapped_column(Integer, default=80)         # 80 or 58
    cut: Mapped[bool] = mapped_column(Boolean, default=True)
    beep: Mapped[bool] = mapped_column(Boolean, default=False)
    device_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # only this tablet prints it
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(String(300), default="")
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Station(Base):
    """Kitchen station (Dapur, Minuman, Roti ...). Each prints its own kitchen ticket."""
    __tablename__ = "cp_station"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(60))
    printer_id: Mapped[int | None] = mapped_column(ForeignKey("cp_printer.id"), nullable=True)
    copies: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Category(Base):
    __tablename__ = "cp_category"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(80))
    sort: Mapped[int] = mapped_column(Integer, default=0)
    station_id: Mapped[int | None] = mapped_column(ForeignKey("cp_station.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Item(Base):
    __tablename__ = "cp_item"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    category_id: Mapped[int | None] = mapped_column(ForeignKey("cp_category.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    price: Mapped[int] = mapped_column(Integer, default=0)             # sen
    takeaway_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    station_id: Mapped[int | None] = mapped_column(ForeignKey("cp_station.id"), nullable=True)  # overrides category
    tax_id: Mapped[int | None] = mapped_column(ForeignKey("cp_tax.id"), nullable=True)
    addon_group_ids: Mapped[list] = mapped_column(JSON, default=list)
    aliases: Mapped[str] = mapped_column(Text, default="")              # other names, comma separated (voice)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    sold_out: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class AddonGroup(Base):
    __tablename__ = "cp_addon_group"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(80))
    min_select: Mapped[int] = mapped_column(Integer, default=0)
    max_select: Mapped[int] = mapped_column(Integer, default=0)        # 0 = no limit
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Addon(Base):
    __tablename__ = "cp_addon"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    group_id: Mapped[int] = mapped_column(ForeignKey("cp_addon_group.id"))
    name: Mapped[str] = mapped_column(String(80))
    price: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Section(Base):
    __tablename__ = "cp_section"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(60))
    sort: Mapped[int] = mapped_column(Integer, default=0)


class DiningTable(Base):
    __tablename__ = "cp_table"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    section_id: Mapped[int | None] = mapped_column(ForeignKey("cp_section.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(40))
    seats: Mapped[int] = mapped_column(Integer, default=4)
    qr_token: Mapped[str] = mapped_column(String(40), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class PaymentMethod(Base):
    __tablename__ = "cp_payment_method"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(12), default="cash")      # cash | qr | card | ewallet | platform | other
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class DeliveryPlatform(Base):
    __tablename__ = "cp_platform"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(60))
    commission_bp: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Payee(Base):
    """A supplier or other party the shop pays, with the account code the auditor's software uses for it."""
    __tablename__ = "cp_payee"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(12), default="purchase")    # purchase | staff | other
    account_code: Mapped[str] = mapped_column(String(40), default="")
    account_name: Mapped[str] = mapped_column(String(120), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ReportEmail(Base):
    __tablename__ = "cp_report_email"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    email: Mapped[str] = mapped_column(String(200))
    shift_close: Mapped[bool] = mapped_column(Boolean, default=True)
    day_close: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class BridgeDevice(Base):
    """A tablet / phone running the MejaPOS app that prints for this outlet."""
    __tablename__ = "cp_device"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    name: Mapped[str] = mapped_column(String(80), default="")
    token_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    pair_code_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    pair_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    app_version: Mapped[str] = mapped_column(String(20), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Shift(Base):
    __tablename__ = "cp_shift"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    number: Mapped[int] = mapped_column(Integer)
    opened_by: Mapped[str] = mapped_column(String(80), default="")
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    opening_float: Mapped[int] = mapped_column(Integer, default=0)
    closed_by: Mapped[str] = mapped_column(String(80), default="")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    counted_cash: Mapped[int | None] = mapped_column(Integer, nullable=True)
    denominations: Mapped[dict] = mapped_column(JSON, default=dict)
    closing_float: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)           # frozen figures at close
    day_closed: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("outlet_id", "number"),)


class CashMove(Base):
    """Cash taken out of / put into the drawer during a shift (not a sale)."""
    __tablename__ = "cp_cash_move"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    shift_id: Mapped[int] = mapped_column(ForeignKey("cp_shift.id"), index=True)
    kind: Mapped[str] = mapped_column(String(4))                         # out (cash paid out) | in | bank (paid online, not from the drawer)
    category: Mapped[str] = mapped_column(String(12), default="")        # purchase | staff | other
    amount: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(200), default="")
    by: Mapped[str] = mapped_column(String(80), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Order(Base):
    __tablename__ = "cp_order"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    number: Mapped[int] = mapped_column(Integer)                         # bill number
    order_type: Mapped[str] = mapped_column(String(10), default="dine_in")  # dine_in | takeaway | delivery
    table_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    label: Mapped[str] = mapped_column(String(60), default="")           # table name / "Takeaway 12" / "GrabFood 881"
    platform_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    platform_name: Mapped[str] = mapped_column(String(60), default="")
    source: Mapped[str] = mapped_column(String(10), default="till")      # till | voice | qr | api
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)  # open | billed | paid | void
    waiter: Mapped[str] = mapped_column(String(80), default="")
    note: Mapped[str] = mapped_column(String(300), default="")
    discount_kind: Mapped[str] = mapped_column(String(8), default="")    # "" | amount | percent
    discount_value: Mapped[int] = mapped_column(Integer, default=0)      # sen, or basis points
    discount_by: Mapped[str] = mapped_column(String(80), default="")
    subtotal: Mapped[int] = mapped_column(Integer, default=0)
    discount: Mapped[int] = mapped_column(Integer, default=0)
    service: Mapped[int] = mapped_column(Integer, default=0)
    tax: Mapped[int] = mapped_column(Integer, default=0)
    rounding: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    shift_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # shift that took the money
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    void_reason: Mapped[str] = mapped_column(String(200), default="")
    void_by: Mapped[str] = mapped_column(String(80), default="")
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", order_by="OrderItem.id",
                                                    cascade="all, delete-orphan")
    payments: Mapped[list["Payment"]] = relationship(back_populates="order", order_by="Payment.id",
                                                     cascade="all, delete-orphan")
    __table_args__ = (UniqueConstraint("outlet_id", "number"), Index("ix_cp_order_outlet_status", "outlet_id", "status"))


class OrderItem(Base):
    __tablename__ = "cp_order_item"
    id: Mapped[int] = PK()
    order_id: Mapped[int] = mapped_column(ForeignKey("cp_order.id"), index=True)
    outlet_id: Mapped[int] = OUTLET()
    item_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(80), default="")
    qty: Mapped[int] = mapped_column(Integer, default=1)
    unit_price: Mapped[int] = mapped_column(Integer, default=0)          # sen, without add-ons
    addons: Mapped[list] = mapped_column(JSON, default=list)             # [{name, price}]
    addons_price: Mapped[int] = mapped_column(Integer, default=0)        # per unit
    tax_bp: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(String(200), default="")
    takeaway: Mapped[bool] = mapped_column(Boolean, default=False)
    station_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(8), default="new")        # new | held | sent | void
    void_reason: Mapped[str] = mapped_column(String(200), default="")
    void_by: Mapped[str] = mapped_column(String(80), default="")
    added_by: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    order: Mapped[Order] = relationship(back_populates="items")

    @property
    def line_total(self) -> int:
        return self.qty * (self.unit_price + self.addons_price)


class Kot(Base):
    """Kitchen order ticket: the items of one order sent to one station at one time."""
    __tablename__ = "cp_kot"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    order_id: Mapped[int] = mapped_column(ForeignKey("cp_order.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    station_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    station_name: Mapped[str] = mapped_column(String(60), default="")
    by: Mapped[str] = mapped_column(String(80), default="")
    source: Mapped[str] = mapped_column(String(10), default="till")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Payment(Base):
    __tablename__ = "cp_payment"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    order_id: Mapped[int] = mapped_column(ForeignKey("cp_order.id"), index=True)
    shift_id: Mapped[int] = mapped_column(ForeignKey("cp_shift.id"), index=True)
    method_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    method_name: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(12))
    amount: Mapped[int] = mapped_column(Integer)                         # what counts towards the bill
    tendered: Mapped[int] = mapped_column(Integer, default=0)
    change: Mapped[int] = mapped_column(Integer, default=0)
    ref: Mapped[str] = mapped_column(String(80), default="")
    by: Mapped[str] = mapped_column(String(80), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=now)
    order: Mapped[Order] = relationship(back_populates="payments")


class PrintJob(Base):
    __tablename__ = "cp_print_job"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    printer_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(10))                        # kot | bill | receipt | report | test
    title: Mapped[str] = mapped_column(String(120), default="")
    doc: Mapped[list] = mapped_column(JSON, default=list)                # printer-independent lines
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(10), default="queued", index=True)
    # queued -> sent (handed to a tablet) -> printed | failed ; no_printer = nothing to print on
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(String(300), default="")
    device_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ExternalRef(Base):
    """An order reference already received from voice / QR / API (never booked twice)."""
    __tablename__ = "cp_external_ref"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    ref: Mapped[str] = mapped_column(String(100))
    order_id: Mapped[int] = mapped_column(Integer)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (UniqueConstraint("outlet_id", "ref"),)


class EmailLog(Base):
    __tablename__ = "cp_email_log"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    kind: Mapped[str] = mapped_column(String(20))
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to: Mapped[str] = mapped_column(Text, default="")
    subject: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(12), default="pending")   # pending | sent | failed | not_set_up
    error: Mapped[str] = mapped_column(String(300), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Audit(Base):
    __tablename__ = "cp_audit"
    id: Mapped[int] = PK()
    outlet_id: Mapped[int] = OUTLET()
    who: Mapped[str] = mapped_column(String(80), default="")
    action: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(String(400), default="")
    amount: Mapped[int] = mapped_column(Integer, default=0)
    at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
