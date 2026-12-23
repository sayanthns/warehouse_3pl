"""Extra services that staff tick on Receiving, Pick Task and Pack Task."""

import frappe
from frappe import _
from frappe.utils import flt

from warehouse_3pl.warehouse_3pl.doctype.rate_card.rate_card import get_active_rate_card
from warehouse_3pl.warehouse_3pl.utils.billing import create_billing_transaction

# The workflow already charges these, so offering them as a tick would bill them twice
AUTOMATIC_CHARGES = {
    ("Receiving", "Per Unit"),
    ("Picking", "Per Unit"),
    ("Packing", "Per Unit"),
    ("Shipping", "Per Order"),
}


@frappe.whitelist()
def get_available_services(client: str, on_date: str | None = None):
    """Services on the client's Rate Card of a date (default today) that staff can tick."""
    frappe.has_permission("Receiving", "read", throw=True)
    return _get_services(client, on_date)


def _get_services(client, on_date=None):
    rate_card = get_active_rate_card(client, on_date)
    if not rate_card:
        return []
    lines = frappe.get_all(
        "Rate Card Line", {"parent": rate_card}, ["activity_type", "uom", "rate"], order_by="idx"
    )
    return [line for line in lines if (line.activity_type, line.uom) not in AUTOMATIC_CHARGES]


def set_services(doc, total_qty, on_date=None):
    """Keep the document's service list equal to the Rate Card. Ticks and quantities are kept."""
    available = {(line.activity_type, line.uom): line for line in _get_services(doc.client, on_date)}
    rows = []
    for row in doc.services:
        line = available.pop((row.activity_type, row.uom), None)
        if line:
            row.rate = line.rate
        elif row.selected:
            frappe.throw(
                _("{0} ({1}) is not on the active Rate Card of {2}. Untick it or add it to the Rate Card.").format(
                    row.activity_type, row.uom, doc.client
                )
            )
        else:
            continue
        if row.selected and not row.qty:
            row.qty = total_qty if row.uom == "Per Unit" else 1
        if row.selected and flt(row.qty) < 0:
            frappe.throw(_("Service {0}: Qty cannot be negative").format(row.activity_type))
        rows.append(row)
    doc.set("services", rows)
    for line in available.values():
        doc.append("services", line)


def charge_services(doc, warehouse_job=None, transaction_date=None):
    """Create one Billing Transaction per ticked service and tell the user."""
    charged = []
    for row in doc.services:
        if row.selected and create_billing_transaction(
            client=doc.client,
            activity_type=row.activity_type,
            qty=row.qty,
            source_doctype=doc.doctype,
            source_name=doc.name,
            uom=row.uom,
            transaction_date=transaction_date,
            warehouse_job=warehouse_job,
        ):
            charged.append(_(row.activity_type))
    if charged:
        frappe.msgprint(_("Charges created: {0}").format(", ".join(charged)), alert=True, indicator="green")
