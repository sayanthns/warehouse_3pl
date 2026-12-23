import frappe
from frappe.model.document import Document
from frappe.query_builder import Order
from frappe.utils import getdate


class RateCard(Document):
    def validate(self):
        self.validate_dates()
        self.validate_duplicate_activities()

    def validate_dates(self):
        if self.effective_to and getdate(self.effective_to) < getdate(self.effective_from):
            frappe.throw("Effective To date cannot be before Effective From date")

    def validate_duplicate_activities(self):
        seen = set()
        for line in self.rate_lines:
            key = (line.activity_type, line.uom)
            if key in seen:
                frappe.throw(f"Duplicate activity: {line.activity_type} ({line.uom}) appears more than once")
            seen.add(key)


def get_active_rate_card(client, on_date=None):
    """Name of the Rate Card that sets the client's prices on a date (default today), or None."""
    on_date = getdate(on_date)
    if card := find_rate_card(client, "Active", on_date, on_date):
        return card.name
    # Work entered late: the card of that day may have been set to Expired since
    card = on_date < getdate() and find_rate_card(client, "Expired", on_date, on_date)
    if card and (card.effective_to or has_later_card(client, on_date)):
        return card.name
    return None


def get_rate_card_of_month(client, month_start, month_end):
    """Rate Card in force on the last day of a month, or else the last one that ended in it."""
    for status in ("Active", "Expired"):
        card = find_rate_card(client, status, month_end, month_end) or find_rate_card(
            client, status, month_start, month_end
        )
        if card:
            return card.name
    return None


def find_rate_card(client, status, from_date, to_date):
    """Latest Rate Card that is in force on at least one day of the period."""
    card = frappe.qb.DocType("Rate Card")
    found = (
        frappe.qb.from_(card)
        .select(card.name, card.effective_to)
        .where((card.client == client) & (card.status == status) & (card.effective_from <= to_date))
        .where(card.effective_to.isnull() | (card.effective_to >= from_date))
        .orderby(card.effective_from, order=Order.desc)
        .limit(1)
    ).run(as_dict=True)
    return found[0] if found else None


def has_later_card(client, on_date):
    """An Expired card without an end date ended when the next card started."""
    return frappe.db.exists("Rate Card", {"client": client, "status": "Active", "effective_from": (">", on_date)})


def get_rate(client, activity_type, uom=None, on_date=None):
    """Rate and minimum charge of an activity for a client on a date (default today)."""
    rate_card_name = get_active_rate_card(client, on_date)
    if not rate_card_name:
        return 0, 0
    filters = {"parent": rate_card_name, "activity_type": activity_type}
    if uom:
        filters["uom"] = uom
    line = frappe.db.get_value("Rate Card Line", filters, ["rate", "minimum_charge"], as_dict=True)
    if line:
        return line.rate or 0, line.minimum_charge or 0
    return 0, 0
