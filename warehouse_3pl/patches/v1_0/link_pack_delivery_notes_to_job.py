import frappe

from warehouse_3pl.warehouse_3pl.utils.billing import get_job_of_order


def execute():
    """Fill Warehouse Job on Delivery Notes that Pack Tasks made before the app did it."""
    pack_tasks = frappe.get_all(
        "Pack Task",
        {"delivery_note": ("is", "set"), "client_order": ("is", "set")},
        ["delivery_note", "client_order"],
    )
    for task in pack_tasks:
        if frappe.db.get_value("Delivery Note", task.delivery_note, "custom_warehouse_job"):
            continue
        warehouse_job = get_job_of_order(task.client_order)
        if warehouse_job:
            frappe.db.set_value(
                "Delivery Note", task.delivery_note, "custom_warehouse_job", warehouse_job, update_modified=False
            )
