frappe.ui.form.on('Pack Task', {
    refresh(frm) {
        const run = (method, message) => warehouse_3pl.run_task_step(
            frm,
            'warehouse_3pl.warehouse_3pl.doctype.pack_task.pack_task.' + method,
            { pack_name: frm.doc.name },
            message
        );
        if (!frm.is_new() && frm.doc.status === 'Pending') {
            frm.add_custom_button(__('Start Packing'), () => run('start_pack', __('Packing started')));
        }
        if (!frm.is_new() && ['Pending', 'In Progress'].includes(frm.doc.status)) {
            frm.add_custom_button(__('Complete Packing'), () => run('complete_pack', __('Order packed'))).addClass('btn-primary');
        }
        if (frm.doc.status === 'Complete' && !frm.doc.delivery_note) {
            frm.add_custom_button(__('Create Delivery Note'), () => run('create_delivery_note', __('Order shipped. Delivery Note created.'))).addClass('btn-primary');
        }
        if (frm.doc.delivery_note) {
            frm.add_custom_button(__('Delivery Note'), function() {
                frappe.set_route('Form', 'Delivery Note', frm.doc.delivery_note);
            }, __('View'));
        }
        if (frm.doc.pick_task) {
            frm.add_custom_button(__('Pick Task'), function() {
                frappe.set_route('Form', 'Pick Task', frm.doc.pick_task);
            }, __('View'));
        }
        if (frm.doc.client_order) {
            frm.add_custom_button(__('Client Order'), function() {
                frappe.set_route('Form', 'Client Order', frm.doc.client_order);
            }, __('View'));
        }
    }
});
