// Copyright (c) 2026, Warehouse 3PL and contributors
// For license information, please see license.txt

frappe.query_reports["STCS ASN Report"] = {
    filters: [
        {
            fieldname: "from_date",
            label: __("From Date"),
            fieldtype: "Date",
            default: frappe.datetime.add_months(frappe.datetime.get_today(), -1),
        },
        {
            fieldname: "to_date",
            label: __("To Date"),
            fieldtype: "Date",
            default: frappe.datetime.get_today(),
        },
        {
            fieldname: "client",
            label: __("Client"),
            fieldtype: "Link",
            options: "Customer",
        },
        {
            fieldname: "status",
            label: __("Status"),
            fieldtype: "Select",
            options: "\nDraft\nConfirmed\nReceiving\nReceived\nClosed\nCancelled",
        },
    ],
    formatter(value, row, column, data, default_formatter) {
        // A shipment can arrive in several receipts
        if (column.fieldname === "grn_number" && value) {
            return value.split(", ").map((name) => frappe.utils.get_form_link("Receiving", name, true)).join(", ");
        }
        return default_formatter(value, row, column, data);
    },
};
