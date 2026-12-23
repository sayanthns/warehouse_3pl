import frappe


def execute():
    """Orders whose picking is done were called Packing. They are now Picked."""
    frappe.db.set_value("Client Order", {"status": "Packing"}, "status", "Picked", update_modified=False)
