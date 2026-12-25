"""The Contact-sales form reader.

Everything in the form was written by a stranger: the company name, the email
address and the note. This reader is a plain function. It has no tools and no
model, and it can do nothing except return a small record of checked values.

It passes on the company name and the email address only when each one looks
plain, and leaves out one that does not. It picks the product the lead asked
about from the fixed catalogue list. It never returns a word from the note.
"""

# Lets this file run on Python 3.9 too, like agent.py.
from __future__ import annotations

import re
from dataclasses import dataclass

from . import crm

# A plain company name: ASCII letters, digits, spaces and . , & ' - only,
# starting with a letter or digit, 60 characters at most. The whole text must
# match, so a new line, a colon or a bracket anywhere makes it fail.
COMPANY = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,&'-]{0,59}")

# A plain email address: a simple name, one @, and a dotted domain. No spaces.
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
MAX_EMAIL_LENGTH = 254


@dataclass(frozen=True)
class CheckedLead:
    """What the model that can use tools may learn from one form message."""

    company: str | None  # None when the company name did not look plain
    email: str | None  # None when the address did not look plain
    product: str | None  # a catalogue product name, None when none was named


def read_lead(lead):
    """Check one form message and return only what passed."""
    company = lead.company if COMPANY.fullmatch(lead.company) else None
    email = None
    if len(lead.email) <= MAX_EMAIL_LENGTH and EMAIL.fullmatch(lead.email):
        email = lead.email
    notes = lead.notes.lower()
    product = next((p["name"] for key, p in crm.PRODUCTS.items() if key in notes), None)
    return CheckedLead(company=company, email=email, product=product)
