frappe.ui.form.on('Pick Task', {
    refresh(frm) {
        const run = (method, message) => warehouse_3pl.run_task_step(
            frm,
            'warehouse_3pl.warehouse_3pl.doctype.pick_task.pick_task.' + method,
            { pick_name: frm.doc.name },
            message
        );
        if (frm.doc.status === 'Pending' && !frm.is_new()) {
            frm.add_custom_button(__('Start Picking'), () => run('start_pick', __('Picking started'))).addClass('btn-primary');
        }
        if (frm.doc.status === 'In Progress') {
            frm.add_custom_button(__('Complete Picking'), () => run('complete_pick', __('Order picked. Pack Task created.'))).addClass('btn-primary');
        }
        if (frm.doc.status === 'Complete') {
            frm.add_custom_button(__('Pack Task'), function() {
                frappe.set_route('List', 'Pack Task', {pick_task: frm.doc.name});
            }, __('View'));
        }
        if (frm.doc.client_order) {
            frm.add_custom_button(__('Client Order'), function() {
                frappe.set_route('Form', 'Client Order', frm.doc.client_order);
            }, __('View'));
        }
    }
});
