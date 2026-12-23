export type Kind = "receive" | "putaway" | "pick" | "pack" | "ship";

export interface Item {
  item_code: string;
  item_name: string;
  uom: string;
  codes: string[];
}

export interface Place {
  warehouse: string;
  label: string;
  codes: string[];
}

export interface Service {
  activity_type: string;
  uom: string;
  selected: boolean;
  qty: number;
}

export interface Row {
  name: string;
  client: string;
  status?: string;
  assigned_to?: string | null;
  assigned_name?: string | null;
  lines?: number;
  qty?: number;
  expected_date?: string;
  supplier_ref?: string;
  item?: Item;
  target?: Place;
  client_order?: string;
  receiving_ref?: string;
  priority?: string;
  ship_by_date?: string;
  client_ref?: string;
  carton_count?: number;
  total_weight_kg?: number;
}

export interface TaskLine extends Item {
  row: string;
  qty: number;
  lot_no?: string;
  place?: Place;
}

export interface Task extends Row {
  can_work: boolean;
  source?: Place;
  lot_no?: string;
  items?: TaskLine[];
  services?: Service[];
  delivery_note?: string;
}

export interface Asn {
  name: string;
  client: string;
  warehouse_job?: string;
  expected_date: string;
  supplier_ref?: string;
  notes?: string;
  is_open: boolean;
  items: (Item & { expected_qty: number; lot_no?: string })[];
  services: Service[];
}
