# Copyright (c) 2026, Administrator and contributors
# For license information, please see license.txt

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


CUSTOMER_INSTRUCTION_FIELDS = {
	"Customer": [
		{
			"fieldname": "custom_customer_instructions_tab",
			"label": "Customer Instructions",
			"fieldtype": "Tab Break",
			"insert_after": "connections_tab",
			"module": "Custom Dashbords",
		},
		{
			"fieldname": "custom_customer_instructions_section",
			"label": "Customer Instructions",
			"fieldtype": "Section Break",
			"insert_after": "custom_customer_instructions_tab",
			"module": "Custom Dashbords",
		},
		{
			"fieldname": "custom_sales_order_note",
			"label": "Sales Order Note",
			"fieldtype": "Small Text",
			"insert_after": "custom_customer_instructions_section",
			"module": "Custom Dashbords",
			"reqd": 0,
		},
		{
			"fieldname": "custom_customer_instructions_column_break",
			"fieldtype": "Column Break",
			"insert_after": "custom_sales_order_note",
			"module": "Custom Dashbords",
		},
		{
			"fieldname": "custom_delivery_note",
			"label": "Delivery Note",
			"fieldtype": "Small Text",
			"insert_after": "custom_customer_instructions_column_break",
			"module": "Custom Dashbords",
			"reqd": 0,
		},
	]
}


def setup_customer_instruction_fields():
	"""Create or update optional Customer instruction note fields idempotently."""
	create_custom_fields(CUSTOMER_INSTRUCTION_FIELDS, ignore_validate=True, update=True)
