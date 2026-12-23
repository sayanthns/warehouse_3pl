import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from warehouse_3pl.warehouse_3pl.utils.uom import get_stock_qty, validate_line_units

OPEN_STATUSES = ("Confirmed", "Receiving")


class ASN(Document):
    def validate(self):
        self.validate_client_is_3pl()
        self.validate_items()

    def on_submit(self):
        self.db_set("status", "Confirmed")

    def on_cancel(self):
        self.db_set("status", "Cancelled")

    @frappe.whitelist()
    def close_asn(self):
        """The rest of the shipment is not coming."""
        self.check_permission("submit")
        check_asn_is_open(self.name)
        self.db_set("status", "Closed")

    @frappe.whitelist()
    def reopen_asn(self):
        self.check_permission("submit")
        if self.docstatus != 1:
            frappe.throw(_("ASN {0} is not submitted").format(self.name))
        status = _get_receiving_status(self.name)
        if status == "Received":
            frappe.throw(_("Everything on ASN {0} has arrived").format(self.name))
        self.db_set("status", status)

    def validate_client_is_3pl(self):
        is_3pl = frappe.db.get_value("Customer", self.client, "is_3pl_client")
        if not is_3pl:
            frappe.throw(f"Customer {self.client} is not a 3PL client")

    def validate_items(self):
        if not self.items:
            frappe.throw("At least one item line is required")
        for row in self.items:
            if row.expected_qty <= 0:
                frappe.throw(f"Row {row.idx}: Expected Qty must be greater than 0")
        validate_line_units(self)


@frappe.whitelist()
def make_receiving(source_name, target_doc=None):
    from frappe.model.mapper import get_mapped_doc

    check_asn_is_open(source_name)
    remaining = {row.name: row.remaining_qty for row in get_remaining_lines([source_name])}

    def set_receiving_line(source, target, source_parent):
        qty = remaining[source.name]
        target.update({"expected_qty": qty, "received_qty": qty, "condition": "Good"})

    doc = get_mapped_doc(
        "ASN",
        source_name,
        {
            "ASN": {
                "doctype": "Receiving",
                "field_map": {
                    "name": "asn",
                    "client": "client",
                    "warehouse_job": "warehouse_job",
                },
                "field_no_map": ["status", "naming_series"],
            },
            "ASN Line": {
                "doctype": "Receiving Line",
                "field_map": {
                    "item_code": "item_code",
                    "lot_no": "lot_no",
                },
                "condition": lambda row: row.name in remaining,
                "postprocess": set_receiving_line,
            },
        },
        target_doc,
    )
    return doc


def check_asn_is_open(name):
    """Locks the ASN, so two receipts cannot both be the last one."""
    asn = frappe.db.get_value("ASN", name, ["status", "docstatus"], as_dict=True, for_update=True)
    if not asn or asn.docstatus != 1 or asn.status not in OPEN_STATUSES:
        frappe.throw(_("ASN {0} is already received or not open").format(name))


def update_receiving_status(name):
    """Called when a receipt of this ASN is submitted or cancelled."""
    status = frappe.db.get_value("ASN", name, "status", for_update=True)
    if status in (*OPEN_STATUSES, "Received"):
        frappe.db.set_value("ASN", name, "status", _get_receiving_status(name))


def _get_receiving_status(name):
    if not get_remaining_lines([name]):
        return "Received"
    return "Receiving" if frappe.db.exists("Receiving", {"asn": name, "docstatus": 1}) else "Confirmed"


def get_remaining_lines(asns):
    """ASN lines that have not fully arrived, with remaining_qty in the stock unit.

    A receipt counts for the line with the same item and lot first, then for any line of the
    item, because staff often do not type the lot. A surplus never counts for another item.
    """
    lines = frappe.get_all(
        "ASN Line",
        {"parenttype": "ASN", "parent": ("in", asns or [""])},
        ["name", "parent", "item_code", "uom", "expected_qty", "lot_no"],
        order_by="parent, idx",
    )
    for line in lines:
        line.remaining_qty = get_stock_qty(line.item_code, line.uom, line.expected_qty)

    arrived = _get_arrived_quantities(asns)
    for same_lot in (True, False):
        for line in lines:
            for row in arrived.get((line.parent, line.item_code), ()):
                if same_lot and (row.lot_no or "") != (line.lot_no or ""):
                    continue
                used = min(line.remaining_qty, row.qty)
                line.remaining_qty = flt(line.remaining_qty - used, 3)
                row.qty = flt(row.qty - used, 3)
    return [line for line in lines if line.remaining_qty > 0]


def _get_arrived_quantities(asns):
    receipts = dict(
        frappe.get_all("Receiving", {"asn": ("in", asns or [""]), "docstatus": 1}, ["name", "asn"], as_list=True)
    )
    arrived = {}
    for row in frappe.get_all(
        "Receiving Line",
        {"parenttype": "Receiving", "parent": ("in", list(receipts) or [""])},
        ["parent", "item_code", "lot_no", "received_qty", "rejected_qty"],
    ):
        # Rejected goods are not in the received quantity, but they did arrive
        row.qty = flt(row.received_qty) + flt(row.rejected_qty)
        arrived.setdefault((receipts[row.parent], row.item_code), []).append(row)
    return arrived
