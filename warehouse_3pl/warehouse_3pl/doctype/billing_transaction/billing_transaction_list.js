frappe.listview_settings['Billing Transaction'] = {
    add_fields: ['invoiced', 'sales_invoice', 'client'],
    get_indicator(doc) {
        return doc.invoiced
            ? [__('Invoiced'), 'green', 'invoiced,=,1']
            : [__('To Invoice'), 'orange', 'invoiced,=,0'];
    },
    onload(listview) {
        if (!frappe.model.can_create('Sales Invoice')) return;
        listview.page.add_action_item(__('Create Sales Invoice'), () => {
            frappe.call({
                method: 'warehouse_3pl.warehouse_3pl.utils.billing.make_invoice_from_charges',
                args: { names: listview.get_checked_items(true) },
                freeze: true,
                callback(r) {
                    if (!r.message) return;
                    const doc = frappe.model.sync(r.message)[0];
                    frappe.set_route('Form', doc.doctype, doc.name);
                },
            });
        });
    },
};
