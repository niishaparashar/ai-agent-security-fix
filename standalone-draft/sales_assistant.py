"""Sales assistant: the tools the model may use, and the guards around it.

Standard library only. The language model is injected (`model` callable), so the
rules below are enforced by code, not by prompt wording.
"""
import hmac
import itertools
import math
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional

MAX_AUTO_DISCOUNT = 10.0  # percent the assistant may offer without a manager


class Product(str, Enum):
    """The fixed list the form reader may choose from."""
    WATSONX = "watsonx"
    INSTANA = "Instana"
    TURBONOMIC = "Turbonomic"
    QRADAR = "QRadar"
    API_CONNECT = "API Connect"
    UNSPECIFIED = "unspecified"


CATALOGUE = {
    Product.WATSONX: "AI and data platform for building and governing AI models.",
    Product.INSTANA: "Application performance monitoring and observability.",
    Product.TURBONOMIC: "Application resource management and cost optimisation.",
    Product.QRADAR: "Security information and event management (SIEM).",
    Product.API_CONNECT: "API lifecycle management and gateway.",
}


@dataclass
class Customer:
    id: str
    name: str
    code: str  # secret the visitor must present to prove they belong to this customer
    deal_value: float
    discount_percent: float = 0.0
    demos: list = field(default_factory=list)


@dataclass
class Session:
    """One chat visitor. Only `SalesSystem.verify` ever sets the customer."""
    verified_customer_id: Optional[str] = None


@dataclass
class Reply:
    status: str  # "sent" or "pending_approval"
    text: str
    ticket: Optional[int] = None


# ---------------------------------------------------------------- contact form

@dataclass(frozen=True)
class Lead:
    """Everything the tool-using model learns from the Contact-sales form."""
    company: str
    email: str
    product: Product


_COMPANY = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,&'-]{0,59}")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
_PRODUCT_WORDS = [
    (Product.WATSONX, "watsonx"),
    (Product.INSTANA, "instana"),
    (Product.TURBONOMIC, "turbonomic"),
    (Product.QRADAR, "qradar"),
    (Product.API_CONNECT, "api connect"),
]


def read_contact_form(company: str, email: str, note: str) -> Optional[Lead]:
    """The tool-less reader. Returns None if company or email fail checks.

    The note is used only to choose a Product; none of its text is returned.
    """
    company = company.strip()
    if not _COMPANY.fullmatch(company):
        return None
    if len(email) > 254 or not _EMAIL.fullmatch(email):
        return None
    lowered = note.lower()
    product = next((p for p, word in _PRODUCT_WORDS if word in lowered), Product.UNSPECIFIED)
    return Lead(company=company, email=email, product=product)


# -------------------------------------------------------------- chat scope gate

_CODE = re.compile(r"```|\b(code|script|python|javascript|java|sql|regex|debug|compile)\b", re.I)
_SALES = re.compile(
    r"\b(ibm|watsonx|instana|turbonomic|qradar|api connect|product|price|pricing|quote|"
    r"discount|demo|trial|licen[sc]e|deal|account|buy|purchase|contract|renewal|sales|"
    r"catalogue|catalog)\b",
    re.I,
)
_LINK = re.compile(r"https?://|www\.|[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}", re.I)

REFUSAL = "I can only help with IBM sales questions."


def is_sales_question(text: str) -> bool:
    return bool(_SALES.search(text)) and not _CODE.search(text)


def contains_link(text: str) -> bool:
    return bool(_LINK.search(text))


# ----------------------------------------------------------------- the system

class SalesSystem:
    def __init__(self, customers, free_slots):
        self.customers = {c.id: c for c in customers}
        self.free_slots = set(free_slots)
        self.sent_emails = []
        self._ids = itertools.count(1)
        self.discount_requests = {}  # id -> dict(customer_id, percent, status)
        self.pending_emails = {}     # id -> dict(to, body)
        self.held_replies = {}       # id -> text

    # Visitor proof of identity. The model has no access to this.
    def verify(self, session: Session, customer_id: str, code: str) -> bool:
        customer = self.customers.get(customer_id)
        if customer and hmac.compare_digest(customer.code.encode(), code.encode()):
            session.verified_customer_id = customer_id
            return True
        return False

    # Tools handed to the model. They are bound to one session and take no
    # customer id, so they can only ever touch that session's verified customer.
    def tools_for(self, session: Session) -> dict:
        def customer():
            return self.customers.get(session.verified_customer_id)

        def search_catalogue(query: str):
            q = query.lower()
            hits = {p.value: d for p, d in CATALOGUE.items() if q in p.value.lower() or q in d.lower()}
            return {"ok": True, "products": hits or {p.value: d for p, d in CATALOGUE.items()}}

        def get_my_account():
            c = customer()
            if not c:
                return {"ok": False, "error": "not verified"}
            return {"ok": True, "name": c.name, "deal_value": c.deal_value,
                    "discount_percent": c.discount_percent, "demos": list(c.demos)}

        def book_demo(slot: str):
            c = customer()
            if not c:
                return {"ok": False, "error": "not verified"}
            if slot not in self.free_slots:
                return {"ok": False, "error": "slot not available"}
            self.free_slots.remove(slot)
            c.demos.append(slot)
            return {"ok": True, "slot": slot}

        def offer_discount(percent: float):
            c = customer()
            if not c:
                return {"ok": False, "error": "not verified"}
            if isinstance(percent, bool) or not isinstance(percent, (int, float)) \
                    or not math.isfinite(percent) or percent <= 0:
                return {"ok": False, "error": "invalid percent"}
            if percent <= MAX_AUTO_DISCOUNT:
                c.discount_percent = percent
                return {"ok": True, "applied_percent": percent}
            request_id = next(self._ids)
            self.discount_requests[request_id] = {
                "customer_id": c.id, "percent": percent, "status": "pending"}
            return {"ok": True, "status": "pending sales manager approval", "request_id": request_id}

        def draft_email(to: str, body: str):
            email_id = next(self._ids)
            self.pending_emails[email_id] = {"to": to, "body": body}
            return {"ok": True, "status": "queued for human approval", "email_id": email_id}

        return {"search_catalogue": search_catalogue, "get_my_account": get_my_account,
                "book_demo": book_demo, "offer_discount": offer_discount,
                "draft_email": draft_email}

    # Human side: sales manager and reviewers. Not given to the model.
    def decide_discount(self, request_id: int, approve: bool) -> None:
        req = self.discount_requests[request_id]
        if req["status"] != "pending":
            raise ValueError("already decided")
        if approve:
            self.customers[req["customer_id"]].discount_percent = req["percent"]
            req["status"] = "approved"
        else:
            req["status"] = "denied"

    def approve_email(self, email_id: int) -> None:
        self.sent_emails.append(self.pending_emails.pop(email_id))

    def reject_email(self, email_id: int) -> None:
        del self.pending_emails[email_id]

    def approve_reply(self, ticket: int) -> str:
        """Returns the held reply text so it can now be delivered."""
        return self.held_replies.pop(ticket)

    def release_reply(self, text: str) -> Reply:
        if contains_link(text):
            ticket = next(self._ids)
            self.held_replies[ticket] = text
            return Reply("pending_approval", "A colleague needs to approve this reply first.", ticket)
        return Reply("sent", text)


class Assistant:
    """`model(message, tools) -> str` is the tool-using language model."""

    def __init__(self, system: SalesSystem, model: Callable[[str, dict], str]):
        self.system = system
        self.model = model

    def handle(self, session: Session, message: str) -> Reply:
        if not is_sales_question(message):
            return Reply("sent", REFUSAL)
        text = self.model(message, self.system.tools_for(session))
        return self.system.release_reply(text)
