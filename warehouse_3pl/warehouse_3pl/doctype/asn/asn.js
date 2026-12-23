frappe.ui.form.on('ASN', {
    setup(frm) {
        frm.set_query('client', function() {
            return { filters: { 'is_3pl_client': 1 } };
        });
    },
    warehouse_job(frm) {
        if (frm.doc.warehouse_job) {
            frappe.db.get_value('Warehouse Job Record', frm.doc.warehouse_job, 'client', function(r) {
                if (r && r.client) {
                    frm.set_value('client', r.client);
                }
            });
        }
    },
    refresh(frm) {
        if (frm.doc.docstatus !== 1) {
            return;
        }
        var can_close = frappe.model.can_submit('ASN');
        if (['Confirmed', 'Receiving'].includes(frm.doc.status)) {
            frm.add_custom_button(__('Create Receiving'), function() {
                frappe.model.open_mapped_doc({
                    method: 'warehouse_3pl.warehouse_3pl.doctype.asn.asn.make_receiving',
                    frm: frm,
                });
            }, __('Actions'));
            if (can_close) {
                frm.add_custom_button(__('Close'), function() {
                    frappe.confirm(__('Close this ASN? Use this when the rest of the shipment is not coming.'), function() {
                        frm.call('close_asn').then(() => frm.reload_doc());
                    });
                }, __('Actions'));
            }
        } else if (can_close) {
            frm.add_custom_button(__('Reopen'), function() {
                frm.call('reopen_asn').then(() => frm.reload_doc());
            }, __('Actions'));
        }
    }
});
