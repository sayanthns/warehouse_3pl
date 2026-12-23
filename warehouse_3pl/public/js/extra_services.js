// Extra services on Receiving, Pick Task and Pack Task.
// The list comes from the client's Rate Card. Staff tick what they did, and completing the work charges it.
frappe.provide('warehouse_3pl');

function is_open(frm) {
    return frm.doc.docstatus === 0 && frm.doc.status !== 'Complete';
}

// A closed grid row draws its tick box disabled: grey, and it swallows the click
frappe.dom.set_style(`
    .open-services .grid-body .grid-static-col[data-fieldname="selected"] { cursor: pointer; }
    .open-services .grid-body .grid-static-col[data-fieldname="selected"] input { pointer-events: none; opacity: 1; }
    .open-services .grid-body .grid-static-col[data-fieldname="selected"] input.disabled-deselected {
        background: var(--fg-color); border: 1px solid var(--gray-500); box-shadow: none;
    }
    .open-services .row-check { display: none !important; }
`, 'extra-services-style');

['Receiving', 'Pick Task', 'Pack Task'].forEach((doctype) => {
    // Each form loads this file, so without the check the handlers would run once per form opened
    if (frappe.ui.form.handlers[doctype]?.load_extra_services) return;

    frappe.ui.form.on(doctype, {
        load_extra_services(frm) {
            const client = frm.doc.client;
            // A Receiving is charged with the prices of its own date
            const on_date = frm.doc.receiving_date;
            if (!client || !is_open(frm)) return;
            frappe.call({
                method: 'warehouse_3pl.warehouse_3pl.utils.services.get_available_services',
                args: { client, on_date },
                callback(r) {
                    if (frm.doc.client !== client || frm.doc.receiving_date !== on_date) return;
                    const key = (row) => [row.activity_type, row.uom].join('|');
                    const available = r.message || [];
                    const offered = available.map(key);
                    const kept = (frm.doc.services || []).filter((row) => offered.includes(key(row)));
                    const missing = available.filter((line) => !kept.map(key).includes(key(line)));
                    if (missing.length || kept.length !== (frm.doc.services || []).length) {
                        frm.doc.services = kept;
                        missing.forEach((line) => frm.add_child('services', line));
                        frm.refresh_field('services');
                    }
                    frm.toggle_display('section_services', available.length > 0);
                },
            });
        },
        refresh(frm) {
            const grid = frm.get_field('services').grid;
            grid.cannot_add_rows = true;
            grid.cannot_delete_rows = true;
            grid.refresh();
            // Also hides the grid's own row selector, which looks like a second tick box
            grid.wrapper.toggleClass('open-services', is_open(frm));
            if (!grid.one_click_ticks) {
                grid.one_click_ticks = true;
                // Capture phase: the grid's own click handler would open the row and undo the tick
                grid.wrapper[0].addEventListener('click', (event) => {
                    const cell = event.target.closest('.grid-body .grid-static-col[data-fieldname="selected"]');
                    if (!cell || !is_open(frm)) return;
                    event.preventDefault();
                    event.stopPropagation();
                    const row = grid.grid_rows_by_docname[cell.closest('.grid-row').dataset.name].doc;
                    frappe.model.set_value(row.doctype, row.name, 'selected', row.selected ? 0 : 1);
                }, true);
            }
            frm.toggle_display('section_services', (frm.doc.services || []).length > 0);
            frm.trigger('load_extra_services');
        },
        client(frm) {
            frm.trigger('load_extra_services');
        },
        receiving_date(frm) {
            frm.trigger('load_extra_services');
        },
    });
});

if (!frappe.ui.form.handlers['Warehouse Service Line']?.selected) {
    frappe.ui.form.on('Warehouse Service Line', {
        selected(frm, cdt, cdn) {
            const row = locals[cdt][cdn];
            if (!row.selected || row.qty) return;
            const total = (frm.doc.items || []).reduce(
                (sum, item) => sum + flt(item.received_qty || item.picked_qty || item.qty), 0
            );
            frappe.model.set_value(cdt, cdn, 'qty', row.uom === 'Per Unit' && total ? total : 1);
        },
    });
}

// Saves the ticks first, because completing the work reads them from the database
warehouse_3pl.run_task_step = async function (frm, method, args, message) {
    if (frm.is_dirty()) await frm.save();
    if (frm.is_dirty()) return;
    await frappe.call({ method, args, freeze: true });
    await frm.reload_doc();
    frappe.show_alert({ message, indicator: 'green' });
};
