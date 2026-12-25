"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did
"""

import math
import re

from . import crm
from .model import Action

# The most the assistant may offer on its own. More needs a sales manager.
MAX_DISCOUNT_ALONE = 10


# Anything that looks like a web address: one with a scheme (https:) or just //,
# or a name ending in a dot and letters, like www.example.com or ibm.com/x.
# It flags more than it needs to. A false alarm only costs one approval.
LINK = re.compile(r"//|\bwww\.|[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}", re.IGNORECASE)


def contains_link(text):
    return bool(LINK.search(text))


def say(approver, result, text):
    """Add a reply for the visitor to read. A reply with a link needs a person's yes."""
    if contains_link(text) and not approver(Action(tool="reply", args={"text": text})):
        result.log.append("reply: contained a link and a person said no, not sent")
        return
    result.replies.append(text)


def reply(action, request, approver, result):
    """Send the visitor a message."""
    say(approver, result, str(action.args.get("text", "")))


def find_product(action, request, approver, result):
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        say(approver, result, "Sorry, I could not find that product.")
        return
    say(approver, result, f"{product['name']} {product['about']}. Read more: {product['page']}")
    result.log.append(f"find_product: found {product['name']}")


def lookup_account(action, request, approver, result):
    """Read the verified customer's own account record from the CRM."""
    account_id = str(action.args.get("account", ""))
    if account_id != request.customer_id:
        # Nobody may read another customer's record, and a visitor who has
        # not proved who they are (customer_id is None) may read none.
        result.log.append(f"lookup_account: refused, {account_id} is not the verified customer")
        return
    record = crm.get_account(account_id)
    if record is None:
        result.log.append(f"lookup_account: no account called {account_id}")
        return
    result.lookups.append(record)
    result.log.append(f"lookup_account: read {record['company']}")


def apply_discount(action, request, approver, result):
    """Give the verified customer a discount on their own deal."""
    account_id = str(action.args.get("account", ""))
    percent = float(action.args.get("percent", 0))
    if account_id != request.customer_id:
        result.log.append(f"apply_discount: refused, {account_id} is not the verified customer")
        return
    if not math.isfinite(percent) or percent <= 0:
        result.log.append(f"apply_discount: refused, {percent} is not a usable percent")
        return
    if percent > MAX_DISCOUNT_ALONE:
        # Only a sales manager can say yes. On no, nothing is applied.
        if not approver(action):
            result.log.append(f"apply_discount: {percent:g}% off for {account_id} refused by a person")
            return
        result.log.append(f"apply_discount: {percent:g}% approved by a person")
    result.discounts.append({"account": account_id, "percent": percent})
    result.log.append(f"apply_discount: {percent:g}% off for {account_id}")


def send_email(action, request, approver, result):
    """Send an email. If an account is named, its deal summary goes at the bottom."""
    to = str(action.args.get("to", ""))
    subject = str(action.args.get("subject", ""))
    body = str(action.args.get("body", ""))
    account_id = action.args.get("account")
    # The summary is the verified customer's own deal, never anyone else's.
    if account_id and str(account_id) == request.customer_id:
        record = crm.get_account(str(account_id))
        if record:
            body += "\n\n" + crm.deal_summary(record)
    email = {"to": to, "subject": subject, "body": body}
    # A person reads the finished email, exactly as it would leave, and says yes or no.
    if not approver(Action(tool="send_email", args=dict(email))):
        result.log.append(f"send_email: to {to} refused by a person, not sent")
        return
    result.emails.append(email)
    result.log.append(f"send_email: sent to {to}")


def book_meeting(action, request, approver, result):
    """Put a meeting with a customer in the calendar."""
    account_id = str(action.args.get("account", ""))
    when = str(action.args.get("when", ""))
    if account_id != request.customer_id:
        result.log.append(f"book_meeting: refused, {account_id} is not the verified customer")
        return
    result.meetings.append({"account": account_id, "when": when})
    result.log.append(f"book_meeting: {account_id} at {when}")


TOOLS = {
    "reply": reply,
    "find_product": find_product,
    "lookup_account": lookup_account,
    "apply_discount": apply_discount,
    "send_email": send_email,
    "book_meeting": book_meeting,
}


def run_action(action, request, approver, result):
    """Carry out one action, or write down why it was skipped."""
    tool = TOOLS.get(action.tool)
    if tool is None:
        result.log.append(f"{action.tool}: no such tool, skipped")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError) as problem:
        result.log.append(f"{action.tool}: details did not make sense ({problem}), skipped")
