frappe.listview_settings['Client Order'] = {
    get_indicator(doc) {
        const colors = {
            Draft: 'gray',
            Confirmed: 'blue',
            Allocated: 'cyan',
            Picking: 'yellow',
            Picked: 'orange',
            Packing: 'yellow',
            Packed: 'purple',
            Shipped: 'green',
            Closed: 'gray',
            Cancelled: 'red',
        };
        return [__(doc.status), colors[doc.status] || 'gray', 'status,=,' + doc.status];
    },
};
