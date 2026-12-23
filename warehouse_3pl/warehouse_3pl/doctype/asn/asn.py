import frappe
from frappe.model.document import Document

from warehouse_3pl.warehouse_3pl.utils.uom import get_stock_qty, validate_line_units


class ASN(Document):
    def validate(self):
        self.validate_client_is_3pl()
        self.validate_items()

    def on_submit(self):
        self.db_set("status", "Confirmed")

    def on_cancel(self):
        self.db_set("status", "Cancelled")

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
                "field_no_map": ["status"],
            },
            "ASN Line": {
                "doctype": "Receiving Line",
                "field_map": {
                    "item_code": "item_code",
                    "lot_no": "lot_no",
                },
                "postprocess": set_receiving_line,
            },
        },
        target_doc,
    )
    return doc


def set_receiving_line(source, target, source_parent):
    # Receiving has no unit of its own: staff count in the stock unit
    qty = get_stock_qty(source.item_code, source.uom, source.expected_qty)
    target.update({"expected_qty": qty, "received_qty": qty, "condition": "Good"})
