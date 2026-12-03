# Copyright (c) 2026, Administrator and contributors
# For license information, please see license.txt

import json
import subprocess
from pathlib import Path

import frappe
import frappe.client
from frappe.desk.form.meta import get_meta
from frappe.tests.classes.integration_test_case import IntegrationTestCase
from frappe.utils import add_days, nowdate

from custom_dashbords.custom_fields import setup_customer_instruction_fields


class TestCustomerInstructionNotes(IntegrationTestCase):
	"""Verify Customer instruction custom fields, API permissions, transaction isolation, and JS popup logic."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.cleanup_records = []
		self.company = self._pick_company()
		self.company_currency = frappe.get_cached_value("Company", self.company, "default_currency") or "INR"
		self.customer_group = (
			"Domestic"
			if frappe.db.exists("Customer Group", "Domestic")
			else (frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups")
		)
		self.territory = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
		self.price_list = (
			"Standard Selling"
			if frappe.db.exists("Price List", "Standard Selling")
			else frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}, "name")
		)
		self.item_code = frappe.db.get_value("Item", {"disabled": 0, "is_sales_item": 1}, "name")
		self.warehouse = frappe.db.get_value(
			"Warehouse", {"company": self.company, "disabled": 0, "is_group": 0}, "name"
		)

	def tearDown(self):
		frappe.set_user("Administrator")
		for dt, dn in reversed(self.cleanup_records):
			try:
				if frappe.db.exists(dt, dn):
					doc = frappe.get_doc(dt, dn)
					if getattr(doc, "docstatus", 0) == 1:
						doc.cancel()
					frappe.delete_doc(dt, dn, ignore_permissions=True, force=True)
			except Exception:
				pass
		frappe.db.commit()
		super().tearDown()

	def _track(self, dt, dn):
		self.cleanup_records.append((dt, dn))

	def _pick_company(self):
		if frappe.db.exists("Company", "Demo"):
			return "Demo"
		default_company = frappe.db.get_single_value("Global Defaults", "default_company")
		if default_company:
			return default_company
		return frappe.db.get_value("Company", {}, "name")

	def _create_customer(self, suffix, so_note=None, dn_note=None):
		doc = frappe.get_doc(
			{
				"doctype": "Customer",
				"naming_series": "D.####",
				"customer_name": f"_Test Note Customer {suffix}",
				"customer_type": "Company",
				"customer_group": self.customer_group,
				"territory": self.territory,
				"default_currency": self.company_currency,
				"gst_category": "Unregistered",
				"custom_sales_order_note": so_note,
				"custom_delivery_note": dn_note,
			}
		).insert(ignore_permissions=True)
		self._track("Customer", doc.name)
		return doc

	def _create_user(self, email, *roles):
		if frappe.db.exists("User", email):
			user = frappe.get_doc("User", email)
		else:
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "Test",
					"last_name": "NotesUser",
					"send_welcome_email": 0,
				}
			).insert(ignore_permissions=True)
			self._track("User", user.name)
		user.roles = []
		for role in roles:
			user.append("roles", {"role": role})
		user.save(ignore_permissions=True)
		frappe.clear_cache(user=user.name)
		return user

	def test_customer_instruction_custom_fields_and_idempotency(self):
		setup_customer_instruction_fields()
		setup_customer_instruction_fields()

		meta = frappe.get_meta("Customer", cached=False)
		tab = meta.get_field("custom_customer_instructions_tab")
		section = meta.get_field("custom_customer_instructions_section")
		so_field = meta.get_field("custom_sales_order_note")
		col_break = meta.get_field("custom_customer_instructions_column_break")
		dn_field = meta.get_field("custom_delivery_note")

		self.assertIsNotNone(tab)
		self.assertEqual(tab.fieldtype, "Tab Break")
		self.assertEqual(tab.label, "Customer Instructions")

		self.assertIsNotNone(section)
		self.assertEqual(section.fieldtype, "Section Break")
		self.assertEqual(section.label, "Customer Instructions")

		self.assertIsNotNone(col_break)
		self.assertEqual(col_break.fieldtype, "Column Break")

		self.assertIsNotNone(so_field)
		self.assertEqual(so_field.fieldtype, "Small Text")
		self.assertEqual(so_field.label, "Sales Order Note")
		self.assertEqual(so_field.reqd, 0)

		self.assertIsNotNone(dn_field)
		self.assertEqual(dn_field.fieldtype, "Small Text")
		self.assertEqual(dn_field.label, "Delivery Note")
		self.assertEqual(dn_field.reqd, 0)

		ordered_names = [f.fieldname for f in meta.fields]
		tab_names = [f.fieldname for f in meta.fields if f.fieldtype == "Tab Break"]
		self.assertEqual(tab_names[-1], "custom_customer_instructions_tab")
		self.assertLess(ordered_names.index("connections_tab"), ordered_names.index("custom_customer_instructions_tab"))
		self.assertLess(ordered_names.index("custom_customer_instructions_tab"), ordered_names.index("custom_customer_instructions_section"))
		self.assertLess(ordered_names.index("custom_customer_instructions_section"), ordered_names.index("custom_sales_order_note"))
		self.assertLess(ordered_names.index("custom_sales_order_note"), ordered_names.index("custom_delivery_note"))

	def test_doctype_js_hooks_loaded_in_form_meta(self):
		so_meta = get_meta("Sales Order")
		dn_meta = get_meta("Delivery Note")

		so_js = so_meta.get("__js") or ""
		dn_js = dn_meta.get("__js") or ""

		self.assertIn("register_customer_note_handler", so_js)
		self.assertIn("custom_sales_order_note", so_js)
		self.assertNotIn("custom_delivery_note", so_js.split("custom_dashbords/custom_dashbords/public/js/sales_order.js")[1])

		self.assertIn("register_customer_note_handler", dn_js)
		self.assertIn("custom_delivery_note", dn_js)
		self.assertNotIn("custom_sales_order_note", dn_js.split("custom_dashbords/custom_dashbords/public/js/delivery_note.js")[1])

	def test_notes_persisted_untruncated_and_not_copied_to_transactions(self):
		long_so_note = ("Dispatch only after QA signoff & PO confirmation.\n" * 25).strip()
		long_dn_note = ("Deliver via Gate 2 before 4 PM; call security.\n" * 25).strip()
		cust = self._create_customer("LONG", so_note=long_so_note, dn_note=long_dn_note)

		reloaded = frappe.get_doc("Customer", cust.name)
		self.assertEqual(reloaded.custom_sales_order_note, long_so_note)
		self.assertEqual(reloaded.custom_delivery_note, long_dn_note)

		# Ensure no extra database fields were added to Sales Order or Delivery Note
		so_meta = frappe.get_meta("Sales Order")
		dn_meta = frappe.get_meta("Delivery Note")
		self.assertIsNone(so_meta.get_field("custom_sales_order_note"))
		self.assertIsNone(so_meta.get_field("custom_delivery_note"))
		self.assertIsNone(dn_meta.get_field("custom_sales_order_note"))
		self.assertIsNone(dn_meta.get_field("custom_delivery_note"))

		# Ensure existing transaction save/reopen behavior remains intact
		if self.item_code and self.warehouse:
			so = frappe.get_doc(
				{
					"doctype": "Sales Order",
					"naming_series": "D202627.-.####",
					"customer": cust.name,
					"company": self.company,
					"currency": self.company_currency,
					"selling_price_list": self.price_list,
					"transaction_date": nowdate(),
					"delivery_date": add_days(nowdate(), 2),
					"items": [
						{
							"item_code": self.item_code,
							"qty": 1,
							"rate": 100,
							"delivery_date": add_days(nowdate(), 2),
							"warehouse": self.warehouse,
						}
					],
				}
			).insert(ignore_permissions=True)
			self._track("Sales Order", so.name)
			so_reloaded = frappe.get_doc("Sales Order", so.name)
			self.assertEqual(so_reloaded.customer, cust.name)

			dn = frappe.get_doc(
				{
					"doctype": "Delivery Note",
					"customer": cust.name,
					"company": self.company,
					"currency": self.company_currency,
					"selling_price_list": self.price_list,
					"posting_date": nowdate(),
					"items": [
						{
							"item_code": self.item_code,
							"qty": 1,
							"rate": 100,
							"warehouse": self.warehouse,
						}
					],
				}
			).insert(ignore_permissions=True)
			self._track("Delivery Note", dn.name)
			dn_reloaded = frappe.get_doc("Delivery Note", dn.name)
			self.assertEqual(dn_reloaded.customer, cust.name)

	def test_permission_enforcement_on_customer_notes_api(self):
		cust_a = self._create_customer("PERM-A", so_note="Secret SO Note A", dn_note="Secret DN Note A")
		cust_b = self._create_customer("PERM-B", so_note="Secret SO Note B", dn_note="Secret DN Note B")

		sales_user = self._create_user("test_notes_sales_user@example.com", "Sales User")
		delivery_only_user = self._create_user("test_notes_delivery_user@example.com", "Delivery User")
		restricted_sales_user = self._create_user("test_notes_restricted_sales@example.com", "Sales User")

		up = frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": restricted_sales_user.name,
				"allow": "Customer",
				"for_value": cust_a.name,
			}
		).insert(ignore_permissions=True)
		self._track("User Permission", up.name)
		frappe.clear_cache(user=restricted_sales_user.name)
		frappe.db.commit()

		# 1. Sales User (has read permission on Customer) can read notes
		frappe.set_user(sales_user.name)
		res = frappe.client.get_value(
			"Customer",
			json.dumps(["custom_sales_order_note", "customer_name"]),
			{"name": cust_a.name},
		)
		self.assertEqual(res.get("custom_sales_order_note"), "Secret SO Note A")

		# 2. Guest cannot access frappe.client.get_value
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			frappe.client.get_value(
				"Customer",
				json.dumps(["custom_sales_order_note", "customer_name"]),
				{"name": cust_a.name},
			)

		# 3. User with only select permission on Customer (Delivery User: select=1, read=0) is blocked
		frappe.set_user(delivery_only_user.name)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.get_value(
				"Customer",
				json.dumps(["custom_delivery_note", "customer_name"]),
				{"name": cust_a.name},
			)

		# 4. User restricted via User Permission to cust_a cannot retrieve cust_b's note
		frappe.set_user(restricted_sales_user.name)
		allowed_res = frappe.client.get_value(
			"Customer",
			json.dumps(["custom_sales_order_note", "customer_name"]),
			{"name": cust_a.name},
		)
		self.assertEqual(allowed_res.get("custom_sales_order_note"), "Secret SO Note A")

		denied_res = frappe.client.get_value(
			"Customer",
			json.dumps(["custom_sales_order_note", "customer_name"]),
			{"name": cust_b.name},
		)
		self.assertEqual(denied_res, {})

	def test_client_js_popup_behavior_via_node(self):
		js_dir = Path(frappe.get_app_path("custom_dashbords", "public", "js"))
		node_script = r"""
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const jsDir = process.argv[1];
const handlers = {};
let msgprints = [];
let hideCount = 0;
let pendingCalls = [];
let canReadCustomer = true;

function createMockDialog() {
	let visible = false;
	const modalHandlers = [];
	return {
		$wrapper: {
			is: (sel) => sel === ':visible' ? visible : false,
			on: (evt, fn) => { if (evt === 'hide.bs.modal') modalHandlers.push(fn); },
		},
		_show() { visible = true; },
		_hide() {
			visible = false;
			modalHandlers.forEach((fn) => fn());
		},
	};
}

let activeDialog = null;

global.__ = (s) => s;
global.frappe = {
	provide: (ns) => {
		const parts = ns.split('.');
		let cur = global;
		for (const p of parts) {
			cur[p] = cur[p] || {};
			cur = cur[p];
		}
		return cur;
	},
	utils: {
		escape_html: (s) => String(s)
			.replace(/&/g, '&amp;')
			.replace(/</g, '&lt;')
			.replace(/>/g, '&gt;')
			.replace(/"/g, '&quot;'),
	},
	model: {
		can_read: (dt) => dt === 'Customer' ? canReadCustomer : true,
	},
	ui: {
		form: {
			on: (dt, obj) => {
				handlers[dt] = handlers[dt] || [];
				handlers[dt].push(obj);
			},
		},
	},
	get msg_dialog() {
		return activeDialog;
	},
	msgprint: (opts) => {
		if (!activeDialog) activeDialog = createMockDialog();
		activeDialog._show();
		msgprints.push(opts);
		return activeDialog;
	},
	hide_msgprint: () => {
		hideCount += 1;
		if (activeDialog) activeDialog._hide();
	},
	call: (opts) => {
		pendingCalls.push(opts);
	},
};

for (const file of ['customer_note_popup.js', 'sales_order.js', 'delivery_note.js']) {
	eval(fs.readFileSync(path.join(jsDir, file), 'utf8'));
}

function makeFrm(doctype, name, customer = '', { dirty = false, isNew = true, visible = true } = {}) {
	return {
		doctype,
		doc: { doctype, name, customer },
		is_dirty: () => dirty,
		is_new: () => isNew,
		$wrapper: {
			closest: () => ({ length: 1 }),
			is: (sel) => sel === ':visible' ? visible : false,
		},
	};
}

function trigger(dt, evt, frm) {
	for (const h of (handlers[dt] || [])) {
		if (h[evt]) h[evt](frm);
	}
}

function resetCapture() {
	msgprints = [];
	pendingCalls = [];
	hideCount = 0;
}

// 1. Open existing Sales Order -> NO automatic popup
resetCapture();
const existingSO = makeFrm('Sales Order', 'SO-0001', 'CUST-SO', { dirty: false, isNew: false });
trigger('Sales Order', 'onload', existingSO);
trigger('Sales Order', 'refresh', existingSO);
assert.strictEqual(pendingCalls.length, 0);
assert.strictEqual(msgprints.length, 0);

// 2. Open existing Delivery Note -> NO automatic popup
resetCapture();
const existingDN = makeFrm('Delivery Note', 'DN-0001', 'CUST-DN', { dirty: false, isNew: false });
trigger('Delivery Note', 'onload', existingDN);
trigger('Delivery Note', 'refresh', existingDN);
assert.strictEqual(pendingCalls.length, 0);
assert.strictEqual(msgprints.length, 0);

// 3. New Sales Order: select Customer with SO note -> popup appears with full text & escaped HTML
resetCapture();
const newSO = makeFrm('Sales Order', 'new-sales-order-1', '', { dirty: false, isNew: true });
trigger('Sales Order', 'onload', newSO);
trigger('Sales Order', 'refresh', newSO);
newSO.doc.customer = 'CUST-1';
trigger('Sales Order', 'customer', newSO);
assert.strictEqual(pendingCalls.length, 1);
assert.deepStrictEqual(pendingCalls[0].args.fieldname, ['custom_sales_order_note', 'customer_name']);
const longNote = 'Line 1 <script>alert(1)</script>\n' + 'X'.repeat(600);
pendingCalls[0].callback({ message: { custom_sales_order_note: longNote, customer_name: 'Acme <Co>' } });
assert.strictEqual(msgprints.length, 1);
assert(msgprints[0].title.includes('Sales Order'));
assert(msgprints[0].message.includes('X'.repeat(600)));
assert(msgprints[0].message.includes('&lt;script&gt;alert(1)&lt;/script&gt;'));
assert(msgprints[0].message.includes('Acme &lt;Co&gt;'));
assert.strictEqual(msgprints[0].primary_action.label, 'Close');
assert.strictEqual(newSO.doc.custom_sales_order_note, undefined);

// 4. Duplicate customer trigger for same customer -> no duplicate request or popup
trigger('Sales Order', 'customer', newSO);
assert.strictEqual(pendingCalls.length, 1);
assert.strictEqual(msgprints.length, 1);

// 5. Select Customer with empty / whitespace SO note -> no popup
resetCapture();
newSO.doc.customer = 'CUST-EMPTY';
trigger('Sales Order', 'customer', newSO);
assert.strictEqual(pendingCalls.length, 1);
assert.strictEqual(hideCount, 1); // closes previous customer's open popup
pendingCalls[0].callback({ message: { custom_sales_order_note: '   \n  ', customer_name: 'Empty Co' } });
assert.strictEqual(msgprints.length, 0);

// 6. Change Customer back to CUST-1 -> popup shows again
resetCapture();
newSO.doc.customer = 'CUST-1';
trigger('Sales Order', 'customer', newSO);
assert.strictEqual(pendingCalls.length, 1);
pendingCalls[0].callback({ message: { custom_sales_order_note: 'First customer note', customer_name: 'Acme' } });
assert.strictEqual(msgprints.length, 1);

// 7. Rapid Customer switching: CUST-A (slow) -> CUST-B (fast) -> only CUST-B appears
resetCapture();
newSO.doc.customer = 'CUST-A';
trigger('Sales Order', 'customer', newSO);
newSO.doc.customer = 'CUST-B';
trigger('Sales Order', 'customer', newSO);
assert.strictEqual(pendingCalls.length, 2);
// CUST-B resolves first
pendingCalls[1].callback({ message: { custom_sales_order_note: 'Note B', customer_name: 'Cust B' } });
assert.strictEqual(msgprints.length, 1);
assert(msgprints[0].message.includes('Note B'));
// Stale CUST-A resolves later -> MUST be ignored
pendingCalls[0].callback({ message: { custom_sales_order_note: 'Stale Note A', customer_name: 'Cust A' } });
assert.strictEqual(msgprints.length, 1);

// 8. Rapid Customer switching: CUST-C (slow) -> cleared -> stale CUST-C resolves -> ignored
resetCapture();
newSO.doc.customer = 'CUST-C';
trigger('Sales Order', 'customer', newSO);
newSO.doc.customer = '';
trigger('Sales Order', 'customer', newSO);
assert.strictEqual(pendingCalls.length, 1);
pendingCalls[0].callback({ message: { custom_sales_order_note: 'Stale Note C', customer_name: 'Cust C' } });
assert.strictEqual(msgprints.length, 0);

// 9. Delivery Note uses custom_delivery_note independently
resetCapture();
const newDN = makeFrm('Delivery Note', 'new-delivery-note-1', '', { dirty: false, isNew: true });
trigger('Delivery Note', 'onload', newDN);
newDN.doc.customer = 'CUST-DN-1';
trigger('Delivery Note', 'customer', newDN);
assert.strictEqual(pendingCalls.length, 1);
assert.deepStrictEqual(pendingCalls[0].args.fieldname, ['custom_delivery_note', 'customer_name']);
pendingCalls[0].callback({ message: { custom_delivery_note: 'Gate 4 delivery', customer_name: 'DN Co' } });
assert.strictEqual(msgprints.length, 1);
assert(msgprints[0].title.includes('Delivery Note'));
assert(msgprints[0].message.includes('Gate 4 delivery'));
assert.strictEqual(newDN.doc.custom_delivery_note, undefined);

// 10. Delivery Note with empty DN note -> no popup
resetCapture();
newDN.doc.customer = 'CUST-DN-EMPTY';
trigger('Delivery Note', 'customer', newDN);
pendingCalls[0].callback({ message: { custom_delivery_note: '', customer_name: 'DN Empty' } });
assert.strictEqual(msgprints.length, 0);

// 11. User without Customer read permission -> no API call, no popup
resetCapture();
canReadCustomer = false;
newDN.doc.customer = 'CUST-NO-PERM';
trigger('Delivery Note', 'customer', newDN);
assert.strictEqual(pendingCalls.length, 0);
assert.strictEqual(msgprints.length, 0);

// 12. Hidden / navigated-away form -> late callback ignored
canReadCustomer = true;
resetCapture();
const awaySO = makeFrm('Sales Order', 'SO-0099', '', { dirty: false, isNew: true, visible: true });
trigger('Sales Order', 'onload', awaySO);
awaySO.doc.customer = 'CUST-AWAY';
trigger('Sales Order', 'customer', awaySO);
awaySO.$wrapper.is = () => false; // user navigated away before response returned
pendingCalls[0].callback({ message: { custom_sales_order_note: 'Should not appear', customer_name: 'Away' } });
assert.strictEqual(msgprints.length, 0);

console.log('ALL_JS_TESTS_PASSED');
"""
		res = subprocess.run(
			["node", "-e", node_script, str(js_dir)],
			capture_output=True,
			text=True,
			check=False,
		)
		self.assertEqual(res.returncode, 0, msg=f"Node JS test failed:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}")
		self.assertIn("ALL_JS_TESTS_PASSED", res.stdout)
