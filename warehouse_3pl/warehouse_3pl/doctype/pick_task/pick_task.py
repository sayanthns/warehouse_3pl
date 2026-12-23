import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime

from warehouse_3pl.warehouse_3pl.utils.services import charge_services, set_services


class PickTask(Document):
    def validate(self):
        if not self.items:
            frappe.throw("At least one pick line is required")
        if self.status != "Complete":
            set_services(self, sum(get_picked_qty(row) for row in self.items))

    def start(self):
        if self.status != "Pending":
            frappe.throw("Can only start a Pending pick task")
        self.db_set("status", "In Progress")
        self.db_set("started_at", now_datetime())

    def complete(self):
        if self.status == "Complete":
            frappe.throw("Pick Task is already complete")
        if not any(get_picked_qty(row) > 0 for row in self.items):
            frappe.throw("Nothing was picked. Enter the picked quantity of at least one line.")
        for row in self.items:
            if row.status == "Pending":
                frappe.db.set_value(
                    "Pick Task Line", row.name,
                    {"picked_qty": row.qty, "status": "Picked"},
                )
        self._create_pack_task()
        self._log_billing()
        self.db_set("status", "Complete")
        self.db_set("completed_at", now_datetime())
        if self.client_order:
            frappe.db.set_value("Client Order", self.client_order, "status", "Picked")

    def _create_pack_task(self):
        self.reload()
        pack_task = frappe.get_doc({
            "doctype": "Pack Task",
            "pick_task": self.name,
            "client_order": self.client_order,
            "client": self.client,
            "status": "Pending",
            "items": [],
        })
        for row in self.items:
            picked = get_picked_qty(row)
            if picked > 0:
                pack_task.append("items", {"item_code": row.item_code, "qty": picked})
        if pack_task.items:
            pack_task.insert(ignore_permissions=True)

    def _log_billing(self):
        from warehouse_3pl.warehouse_3pl.utils.billing import create_billing_transaction, get_job_of_order

        total_picked = sum(get_picked_qty(row) for row in self.items)
        if total_picked > 0:
            create_billing_transaction(
                client=self.client,
                activity_type="Picking",
                qty=total_picked,
                source_doctype="Pick Task",
                source_name=self.name,
                uom="Per Unit",
                warehouse_job=get_job_of_order(self.client_order),
            )
        charge_services(self, get_job_of_order(self.client_order))


def get_picked_qty(row):
    """A short line keeps what was really picked, which can be 0. Other lines are picked in full."""
    if row.status == "Short":
        return row.picked_qty or 0
    return row.picked_qty or row.qty


@frappe.whitelist()
def start_pick(pick_name):
    doc = frappe.get_doc("Pick Task", pick_name)
    doc.check_permission("write")
    doc.start()
    frappe.db.commit()

@frappe.whitelist()
def complete_pick(pick_name):
    doc = frappe.get_doc("Pick Task", pick_name)
    doc.check_permission("write")
    doc.complete()
    frappe.db.commit()
