from contextlib import contextmanager

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import today

from warehouse_3pl.warehouse_3pl.doctype.pick_task.pick_task import get_picked_qty
from warehouse_3pl.warehouse_3pl.utils.billing import create_billing_transaction, get_job_of_order
from warehouse_3pl.warehouse_3pl.utils.services import charge_services, set_services


@contextmanager
def _system_user():
    """ERPNext checks access to items and ledger accounts while it saves a Delivery Note, even with
    ignore_permissions. Warehouse staff have neither and should not need them: the caller has already
    checked that this user may ship the order."""
    user = frappe.session.user
    frappe.session.user = "Administrator"
    try:
        yield
    finally:
        frappe.session.user = user


class PackTask(Document):
    def validate(self):
        if not self.items:
            frappe.throw("At least one pack line is required")
        if self.status != "Complete":
            set_services(self, sum(row.qty for row in self.items))

    def start(self):
        if self.status != "Pending":
            frappe.throw(_("Packing has already started"))
        self.db_set("status", "In Progress")
        self._set_order_status("Packing")

    def complete(self):
        """Goods are packed. They leave stock later, with create_delivery_note."""
        if self.status == "Complete":
            frappe.throw("Pack Task is already complete")
        self._log_billing()
        self.db_set("status", "Complete")
        self._set_order_status("Packed")

    def create_delivery_note(self):
        """Ship the packed goods: submit a Delivery Note and charge shipping."""
        if self.status != "Complete":
            frappe.throw(_("Complete packing before you create the Delivery Note"))
        if self.delivery_note:
            frappe.throw(_("Delivery Note {0} already exists for this Pack Task").format(self.delivery_note))

        items = self._get_items_to_ship()
        dn = frappe.get_doc({
            "doctype": "Delivery Note",
            "customer": self.client,
            "company": frappe.db.get_value("Warehouse", items[0]["warehouse"], "company"),
            "posting_date": today(),
            "client": self.client,
            "custom_warehouse_job": get_job_of_order(self.client_order),
            "items": items,
        })
        with _system_user():
            dn.insert(ignore_permissions=True)
            dn.submit()
        user = frappe.session.user
        dn.db_set({"owner": user, "modified_by": user}, update_modified=False)
        self.db_set("delivery_note", dn.name)
        self._charge_shipping()
        self._set_order_status("Shipped")
        return dn.name

    def _get_items_to_ship(self):
        """Packed quantities, taken from the bins they were picked from."""
        picked = frappe.get_all(
            "Pick Task Line",
            {"parent": self.pick_task or "", "parenttype": "Pick Task"},
            ["item_code", "from_location", "picked_qty", "qty", "status"],
            order_by="idx",
        )
        for line in picked:
            line.left = get_picked_qty(line)

        items = []
        for row in self.items:
            to_ship = row.qty
            for line in picked:
                qty = min(to_ship, line.left) if line.item_code == row.item_code and line.from_location else 0
                if qty > 0:
                    items.append(self._get_delivery_row(row.item_code, qty, line.from_location))
                    line.left -= qty
                    to_ship -= qty
            if to_ship > 0:
                # Not picked through a Pick Task: use any bin that holds the item
                warehouse = frappe.db.get_value(
                    "Bin", {"item_code": row.item_code, "actual_qty": (">", 0)}, "warehouse"
                )
                if not warehouse:
                    frappe.throw(_("No stock of {0} found to ship").format(row.item_code))
                items.append(self._get_delivery_row(row.item_code, to_ship, warehouse))
        return items

    def _get_delivery_row(self, item_code, qty, warehouse):
        return {
            "item_code": item_code,
            "qty": qty,
            "warehouse": warehouse,
            "rate": 0,
            "allow_zero_valuation_rate": 1,
        }

    def _set_order_status(self, status):
        if self.client_order:
            frappe.db.set_value("Client Order", self.client_order, "status", status)

    def _log_billing(self):
        warehouse_job = get_job_of_order(self.client_order)
        total_packed = sum(row.qty for row in self.items)
        if total_packed > 0:
            create_billing_transaction(
                client=self.client,
                activity_type="Packing",
                qty=total_packed,
                source_doctype="Pack Task",
                source_name=self.name,
                uom="Per Unit",
                warehouse_job=warehouse_job,
            )
        charge_services(self, warehouse_job)

    def _charge_shipping(self):
        charge = {
            "source_doctype": "Pack Task",
            "source_name": self.name,
            "activity_type": "Shipping",
            "uom": "Per Order",
        }
        # A Delivery Note made again after a cancellation is still one shipment
        if not frappe.db.exists("Billing Transaction", charge):
            create_billing_transaction(
                client=self.client, qty=1, warehouse_job=get_job_of_order(self.client_order), **charge
            )


def release_cancelled_delivery_note(doc, method=None):
    """Delivery Note on_cancel: the order is packed again, not shipped."""
    for name in frappe.get_all("Pack Task", {"delivery_note": doc.name}, pluck="name"):
        pack_task = frappe.get_doc("Pack Task", name)
        pack_task.db_set("delivery_note", None)
        pack_task._set_order_status("Packed")


@frappe.whitelist()
def start_pack(pack_name):
    doc = frappe.get_doc("Pack Task", pack_name)
    doc.check_permission("write")
    doc.start()


@frappe.whitelist()
def complete_pack(pack_name):
    doc = frappe.get_doc("Pack Task", pack_name)
    doc.check_permission("write")
    doc.complete()
    frappe.db.commit()


@frappe.whitelist()
def create_delivery_note(pack_name):
    doc = frappe.get_doc("Pack Task", pack_name)
    doc.check_permission("write")
    return doc.create_delivery_note()
