import frappe

from warehouse_3pl.warehouse_3pl.utils.billing import get_job_of_order


def execute():
    """Fill Warehouse Job on Pick Task and Pack Task charges made before the app did it."""
    charges = frappe.get_all(
        "Billing Transaction",
        {"source_doctype": ("in", ["Pick Task", "Pack Task"]), "warehouse_job": ("is", "not set")},
        ["name", "source_doctype", "source_name"],
    )
    for charge in charges:
        client_order = frappe.db.get_value(charge.source_doctype, charge.source_name, "client_order")
        warehouse_job = get_job_of_order(client_order)
        if warehouse_job:
            frappe.db.set_value(
                "Billing Transaction", charge.name, "warehouse_job", warehouse_job, update_modified=False
            )
