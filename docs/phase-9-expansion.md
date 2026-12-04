# Phase 9: operational expansion

## Current sequence

On 2026-12-03, the product owner deferred payment integration to the final phase
and requested that feature development move forward. Phase 9 is now the active
feature workstream. Phase 8 remains deferred and incomplete; its implementation,
verification notes and unfinished provider setup are retained. This changes the
work sequence, not the original PRD phase numbering or production release gates.

Billing onboarding defaults off (`BILLING_ONBOARDING_ENABLED=false`): default
login and new-business setup reach the dashboard. Explicit safe login destinations
and manual subscription pages remain available. Razorpay and subscription quota
enforcement remain off unless intentionally configured. The ignored local dotenv
also disables Standard Checkout. No Live provider action is part of this phase.

## Delivery order

1. Supplier directory: tenant-scoped contacts, search, pagination, edits,
   archive/restore, permissions and atomic audit history.
2. Purchasing: draft purchase orders linked to suppliers and catalogue items,
   review/issue/cancel transitions, immutable issued terms and totals.
3. Inventory: warehouses, goods receipts, quantity movements, transfers,
   reorder alerts and reconciliation. Opening balances and valuation remain extensions.
4. Advanced reports: purchase and inventory reports backed by verified movement
   and purchasing data, with controlled exports.
5. Final payment phase: return to Phase 8, complete Test-mode recurring plans,
   webhook verification, scheduled processing/reconciliation, billing lifecycle,
   end-to-end provider checks and the reviewed transition to Live payments.

Supplier contacts, purchase orders and quantity inventory are implemented locally.
Purchase/inventory operational reports are also implemented. Custom dashboards,
profitability, stock aging and the remaining inventory extensions retain their
own release gates.
Manufacturing and complex approval workflows still require separate scoping.

## Supplier directory

The first slice adds **Purchasing → Suppliers** at `/suppliers/`. Contacts include
name, organization, email, phone, address and optional two-letter country code.
The list defaults to active suppliers with archived/all filters, contact search
and 25 rows per page. Archive is reversible; supplier records are not deleted.
No supplier payment, purchase order, tax compliance or stock posting is implied.

All active tenant members may view suppliers. Owner, Admin and Manager may create,
edit, archive and restore. Staff and Viewer have read access. Services recheck
current membership inside a transaction after locking the tenant. Cross-business
IDs return 404; caller-provided tenant/actor/status fields are not editable.
Supplier mutations and audit events commit atomically. Supplier records are
included in financial restore manifests and synthetic restore drills.

Apply `purchasing.0001_initial` before serving the new navigation link. Billing's
unreleased Standard Checkout code remains a separate retained workstream and has
its own `billing.0009_checkoutorder` migration.

Local verification: 339 backend tests passed, one SDK check skipped and 92 subtests
passed, including supplier isolation, role enforcement, audit rollback and actual
local financial restore drills. The combined desktop/mobile suite passed 21 cases
with 3 viewport-specific skips, including supplier create/edit/archive/restore,
accessibility and reflow checks. Ruff, migration consistency, stylesheet build,
diff whitespace and credential scans passed. This slice is implemented and checked
locally at that checkpoint; see the release status below.


## Purchase orders

The second slice adds **Purchasing → Purchase orders** at `/purchase-orders/`.
Owners, Admins and Managers can prepare, edit, issue or cancel orders; other active
members have read access. Orders must use an active supplier and active catalog
items from the same business. Issuance rechecks those references. A draft captures
supplier contact details and item names/SKUs/units when saved. Issuance preserves
those reviewed snapshots even if contacts or catalog details change later.

Enter an explicit purchase unit price; the catalog selling price is never used
as a supplier cost. The current scope uses INR, quantities up to 999999.9999 and
unit prices up to 9999999999.9999, with four decimal places. Each quantity × price
is rounded half-up to two decimals before summing. There are 1–100 lines; invalid,
nonfinite, excessive-precision or out-of-range amounts are rejected. Totals are
before tax. GST, discounts, receipts, inventory valuation and supplier payments
are not part of this slice.

Saving drafts uses request keys and revision checks to prevent duplicates and
stale overwrites. Issuing assigns a business-scoped sequential `PO-000001` number
and makes the saved terms read-only. Cancellation requires a reason, retains
issued numbers and lines, and preserves history. All mutations, audit events,
request keys and sequence updates commit atomically. Tenant-first locking
serializes financial changes and concurrent numbering. Catalog rows are locked
while snapshotting/issuing. Issuing records the order inside the app; it does not
email a supplier or place an external order.

Apply `purchasing.0002_purchaseordersequence_purchaseorder_and_more` after the
supplier migration. Purchase order headers, lines and sequences are included in
restore manifests. Real local restore drills verify an issued order's number,
contact snapshot, line amounts, total and next sequence value after restoration.
See the release status below for publication and deployment state.

Purchase-order verification: 353 backend tests passed, with one SDK skip and 100
passing subtests. Coverage includes decimal rounding/bounds, duplicate request
keys, stale revisions, issued snapshots, archived/foreign references, permissions,
atomic audit rollback, concurrent numbering and restored financial records. The
combined desktop/mobile suite passed 23 cases with 3 viewport-specific skips.
After final UI refinements, the two purchase-order journeys passed again against
a restarted review server. Ruff, Django checks, migration consistency, stylesheet
build, diff whitespace and credential exclusion checks passed. Payment activation
remains deferred.


## Warehouses and quantity inventory

The third slice adds **Inventory** at `/inventory/`, with warehouse setup,
per-warehouse product balances, movement history, transfers and in-app low-stock
alerts. Owner, Admin and Manager can post changes; Staff and Viewer have read
access. All reads and writes are tenant-scoped, and current membership is checked
again in write services. Payment integration and paid-module enforcement remain
deferred; this slice uses workspace roles, without activating Basic/Pro billing.

Create warehouses under `/inventory/warehouses/`. Codes are normalized uppercase
and unique per business. A warehouse can be archived only when all balances are
zero; its code cannot change after any movement. Names and addresses can still be
edited, with revision checks to reject stale updates. Archiving does not erase
history.

Open an issued purchase order and choose **Receive goods**. Receive any positive
portion of one or more product lines into one active warehouse, up to 100 lines
per receipt. The service checks the remaining quantity across all unreversed
receipts; duplicate lines and over-receiving are rejected. A delivery reference
is required, normalized uppercase and reserved per order even after reversal.
Receipt dates must fall between the order date and the business's current date.
Cancelling a partially received order keeps its stock and receipts, but prevents
further receipts against the cancelled order.

Services never enter stock. Products need an explicit unit, matching the unit on
the issued order. Product type and unit cannot change through Catalog once an
issued purchase order or stock setup uses the item; create a separate item for a
different unit instead. Item names, SKU and selling prices remain editable. Stock
movement names and units preserve posting-time snapshots. Existing archived
products can be transferred, but must be restored before further goods receipts.

All quantities use exact decimals with up to four places. Order-line receipts
must also fit the purchase-order quantity limit. Warehouse balances and transfer
quantities are bounded by 99999999999999.9999. Transfers post a debit and matching
credit atomically; insufficient source stock or a destination overflow rolls back
the whole transfer. Repeated request keys reuse the original operation, while
changed payloads under the same key are rejected. Every stock mutation is audited
inside its transaction, and tenant-first locking serializes posting and receipt
quantity checks. Concurrent tests cover competing receipts and transfers.

Mistaken receipts can be reversed with a required reason if their full quantities
are still available in the original warehouse. Reversal adds negative movements,
restores the order's outstanding quantities and keeps original receipt lines.
It does not reopen a cancelled purchase order. Use a new delivery reference for a
corrected receipt. Correct transfers using a new transfer in the opposite
direction. Movement and receipt-line history cannot be updated or deleted through
model/query APIs. PostgreSQL triggers also reject UPDATE and DELETE statements
on those history tables.

Set a positive reorder point per product/warehouse to show an alert at or below
that quantity. Zero disables the alert. Alerts appear in Inventory and can be
filtered; no notification emails or automatic purchase orders are sent. Archived
warehouses and products are excluded from active alerts.

Apply `inventory.0001_initial` and `inventory.0002_immutable_stock_history` with
`python manage.py migrate` before serving this code. The read-only operator check
`python manage.py check_stock --tenant BUSINESS_UUID` compares balances, units,
receipt/reversal postings and paired transfers. It briefly locks the business to
avoid comparing different stages of a concurrent posting. Inventory tables are
included in restore manifests. Local restore drills check nonzero balances,
transfers, reversals, reconciliation and the restored database's history trigger.

This is a received-quantity ledger, not a complete perpetual-inventory or costing
system. Balances start at zero. Opening balances, stocktakes, supplier returns,
reservations, lots/serials, unit conversions, stock valuation and automatic stock
outflows from sales invoices are not implemented. No accounts-payable posting,
shipping arrangement, supplier communication or payment is performed by stock
posting. These extensions and advanced reporting retain their own release gates.

Local verification: 375 backend tests passed, one SDK check skipped, and 115
subtests passed. The full desktop/mobile browser suite passed 25 cases with 3
viewport-specific skips. The inventory journey covers warehouse/product setup,
partial receipts, over-receiving rejection, paired transfers, threshold alerts,
insufficient-stock reversal rejection, successful reversal and order progress.
Forms, history and alert pages passed automated accessibility and reflow checks.
Ruff, Django checks, migration consistency and stylesheet builds passed. See the release status below for publication and deployment state.

Movement history searches include the saved posting-time product name as well as
the current catalog name/SKU. The focused 22-test inventory suite passed again
after adding coverage for searches following a catalog rename.


## Purchase and inventory operational reports

Open **Insights → Purchase & inventory reports** at `/reports/operations/`.
Reports show purchase-order states and issued value before tax, issued totals by
supplier, current outstanding product quantities, current warehouse stock, active
low-stock positions, and movement quantities grouped by type and unit. Quantities
in different units are never combined or converted.

Date filters include both endpoints. Orders are selected by their order dates and
show their current status; drafts/cancelled orders are excluded from issued-value
summaries. Outstanding goods show current remaining quantities for those selected
issued orders, counting all unreversed receipts. Stock balances are current and
are never backdated by the date filter. Warehouse filters apply to stock/movements;
orders remain business-wide because unreceived goods have no warehouse allocation.

Movement dates use the business timezone and the posting operation timestamp:
receipt creation, receipt reversal or transfer creation. Both transfer legs use
the same timestamp, including at midnight boundaries. Reversal activity is shown
on its own posting date, not moved back onto the original receipt's date. These
are operational reports, not historical stock valuation, financial statements,
accounts-payable balances or profitability calculations.

Active business members can read reports. Owner/Admin/Manager can export one of
four datasets: purchase orders, outstanding goods, stock balances and stock
movements. Exports preserve filters, contain an `as_of_utc` column, reject datasets
over 10,000 rows and escape spreadsheet-formula text cells. Numeric signed movement
quantities remain numeric. CSV data is materialized under the posting lock before
download; the lock is released before sending the response. Report and export
responses disable shared caching. All datasets and warehouse choices are scoped
to the current business. Foreign warehouses or invalid dates return validation
errors, without falling back to unfiltered data. Each main table is paginated at
25 rows; pagination preserves filter and other page parameters.

The reporting slice requires no schema migration. Local backend verification:
383 tests passed, one SDK test skipped and 115 subtests passed. Eight focused
report tests cover totals without join duplication, unit separation, business-day
boundaries, current-state semantics, role/tenant restrictions, CSV safety, export
limits and multi-page filtering. Payment activation remains deferred.
The combined browser suite passed 29 cases with 3 viewport-specific skips,
including owner CSV downloads, viewer export denial, pagination, accessibility
and narrow-screen checks. Ruff, Django checks, migration consistency and the
stylesheet build passed.

## Publication status

Core purchasing and inventory source was committed and pushed as `4d327e7`.
[Its CI run](https://github.com/amalshaaji/kanakkupro/actions/runs/47155440386) passed.
The operational report slice follows that source; deployment verification will be
recorded after its release checks finish.


### Live release — 2026-12-04 (Asia/Kolkata)

Operational report commit `c609546` passed
[CI](https://github.com/amalshaaji/kanakkupro/actions/runs/47158842955) and is live in
Render deploy `dep-dc8vgie7bikc739v3bpg`, including the earlier purchasing and
inventory commit. Both health endpoints returned 200 with status `ok` on final
checks; the first liveness request timed out and passed on recheck. Supplier,
purchase-order, inventory, operations-report and CSV routes redirected anonymous
requests to sign-in, and the purchase-order JavaScript asset returned 200.

Runtime log inspection could not be completed because the Render connector
returned `Transport closed`. The live deploy status is confirmed; migration
completion and absence of runtime errors were not separately verified from logs.
No production write workflow or provider payment was performed. Payment setup
remains deferred. See [release evidence](evidence/phase9-expansion-release-2026-12-04.json).
