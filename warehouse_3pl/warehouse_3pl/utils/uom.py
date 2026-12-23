import frappe
from erpnext.stock.doctype.item.item import get_uom_conv_factor
from frappe import _
from frappe.utils import flt


def get_stock_qty(item_code, uom, qty):
    """Quantity of an ASN or order line in the item's stock unit, for example 5 boxes as 60 pieces.

    A line without a known conversion counts as the stock unit. New lines cannot be saved like
    that, but older ones kept the default unit "Nos" and meant the stock unit.
    """
    return flt(flt(qty) * (_find_conversion_factor(item_code, uom) or 1), 3)


def validate_line_units(doc):
    for row in doc.items:
        # Frappe reports a missing item itself, after this check
        if row.item_code and not _find_conversion_factor(row.item_code, row.uom):
            frappe.throw(
                _("Row {0}: item {1} has no conversion from {2} to {3}. Add {2} to the UOMs table of the item, or use {3}.").format(
                    row.idx,
                    frappe.bold(row.item_code),
                    frappe.bold(row.uom),
                    frappe.bold(frappe.get_cached_value("Item", row.item_code, "stock_uom")),
                )
            )


def _find_conversion_factor(item_code, uom):
    """Same lookup as ERPNext's get_conversion_factor, which returns 1 when there is none."""
    stock_uom, template = frappe.get_cached_value("Item", item_code, ["stock_uom", "variant_of"])
    if not uom or uom == stock_uom:
        return 1
    for parent in filter(None, (item_code, template)):
        if factor := frappe.db.get_value("UOM Conversion Detail", {"parent": parent, "uom": uom}, "conversion_factor"):
            return factor
    return get_uom_conv_factor(uom, stock_uom)
