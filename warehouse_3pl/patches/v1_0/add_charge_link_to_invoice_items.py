from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from warehouse_3pl.warehouse_3pl.custom_fields.setup import get_custom_fields


def execute():
    create_custom_fields({"Sales Invoice Item": get_custom_fields()["Sales Invoice Item"]})
