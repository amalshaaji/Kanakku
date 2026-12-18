# Phase 9: operational expansion

## Current sequence

On 2026-12-03, the product owner deferred payment integration to the final phase
and requested that feature development move forward. Phase 9 expansion became
the active feature workstream; supplier, purchasing, inventory, dispatch and
operational-report slices were subsequently implemented. On 2026-12-06, Live
billing preparation resumed after the expansion release. Phase 8 remains
incomplete pending provider configuration and release gates; inventory valuation
is implemented and verified locally after stock aging shipped. Invoice gross-margin
estimates are now implemented locally; custom dashboards and broader profitability
remain unimplemented. This records execution
order without changing the original PRD phase numbering or release gates.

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
   reorder alerts and reconciliation. Opening stock and stocktakes extend the
   quantity ledger; moving-average valuation accompanies costed movements.
4. Advanced reports: purchase, inventory and current invoice gross-margin reports
   backed by issued documents and recorded stock costs, with controlled exports.
5. Final payment phase: return to Phase 8, complete Test-mode recurring plans,
   webhook verification, scheduled processing/reconciliation, billing lifecycle,
   end-to-end provider checks and the reviewed transition to Live payments.

Supplier contacts, purchase orders and quantity inventory are implemented locally.
Purchase/inventory operational reports and stock aging are deployed to AWS in
`5a8ceb6`. Moving-average valuation and invoice gross-margin reporting are implemented
and verified locally. Custom dashboards and the remaining inventory extensions
retain their own release gates.
Manufacturing and complex approval workflows still require separate scoping.

## MyBizMaster feature comparison

Scope is based on the [public feature catalogue](https://mybizmaster.com/features).
The [portal](https://portal.mybizmaster.com/) returned no readable workflow
details, so private screens and configuration remain unverified.

| Workflow | Kanakku coverage | Remaining work |
| --- | --- | --- |
| Sales and purchasing | GST invoices, counter sale, purchase orders, receipts, dispatches and corrections | Quotes, exchange workflow and store shifts |
| Inventory | Warehouse transfers, stocktakes, reorder alerts and valuation. Counter sale accepts an exact SKU on Enter, including scanner input | Batch and expiry tracking, serial and IMEI history, variants and barcode labels |
| Finance | Receivables, payment records, financial exports and profitability reports | General ledger, bank reconciliation and tax preparation workflows |
| Customers | Customer directory and billing history | CRM pipeline, loyalty, marketing, business messaging and support tickets |
| Commerce and fulfilment | Dispatch and returns to stock | Online storefront, wholesale portal, courier tracking and COD reconciliation |
| Multi-location | Warehouses and workspace roles | Outlet-level permissions, franchise reporting and royalties |
| Industry workflows | Shared billing and inventory | Pharmacy, apparel, transport, contractor, solar, EV and repair workflows |

## Phased feature expansion

Finish Phase 9.1 with product exchanges and shift summaries. Then prioritize
inventory traceability (9.2), accounting (9.3), and the customer timeline
(the first slice of 9.4), in that order. Use the resulting stock, financial,
and customer records for the later storefront, outlet reports, and business
assistant.


| Phase | Deliverables | Completion check |
| --- | --- | --- |
| 9.1 Retail counter | Exact SKU scanning, barcode labels, size and color variants, exchanges and shift summaries | Scan a variant into a sale, issue the invoice, then exchange it and reconcile stock and payment |
| 9.2 Inventory traceability | Batches, expiry dates, first-expiring stock selection, serial and IMEI tracking, and warehouse movement history | Trace a batch or serial from receipt through transfer, sale and return |
| 9.3 Accounting and compliance | General ledger, journal entries, bank reconciliation, GST preparation exports and a daybook | Reconcile a month of sales, purchases, returns and payments to the ledger and bank feed |
| 9.4 CRM and service | Leads, deals, follow-ups, quotes, customer history, loyalty, support tickets and service deadlines | Convert a lead to a sale, apply loyalty credit and resolve a ticket with its history intact |
| 9.5 Customer communications | Consent records, email and WhatsApp integration, shared inbox, campaign segments, templates and chatbot handoff | Send a test message to a consenting contact and process opt-out and human handoff |
| 9.6 Online commerce and logistics | Storefront, wholesale catalogue and pricing, online orders, pick-pack-dispatch, courier tracking, returns and COD reconciliation | Fulfil and return an online order against the same stock ledger used by the counter |
| 9.7 Outlets and franchise operations | Outlet permissions, consolidated reporting, outlet profitability, franchise controls and branding | Reconcile outlet totals at headquarters and verify cross-outlet access boundaries |
| 9.8 Industry modules | Apparel, pharmacy, repair, transport, contractor, solar and EV workflows as separate releases | Validate each module with its own workflow, permissions and records before release |
| 9.9 Mobile and business assistant | Mobile workflows for priority tasks, then natural-language reporting and reviewed business actions | Verify mobile sales and stock tasks, and confirm assistant actions respect workspace permissions and audit history |

Phase 9.1 is implemented locally. SKU scanning, printable Code 128 labels, and
size and colour variants are implemented locally. Each variant has an
independent SKU, price, stock record and label. Existing parent products
remain sellable. The exchange review page links the original invoice to existing return and
credit workflows and prefills a replacement invoice. Partial dispatch returns are implemented locally. Each return restores
stock to the original warehouse and preserves the dispatch cost basis.
The exchange review calculates the estimated price difference from recorded
returns and an issued replacement invoice. Authorized staff can record an externally completed settlement once per
dispatch and replacement invoice. This record does not post invoice payments
or transfer money. The cashier shift summary groups payments and reversals
recorded by the signed-in user over a workspace-local window, including
overnight shifts. It compares opening cash and net cash movements with a
cashier-entered count. Counts are calculated on demand.

### Phase status

| Phase | Status | Next or remaining work |
| --- | --- | --- |
| 9.1 Retail counter | Implemented locally | Release verification and deployment |
| 9.2 Inventory traceability | Complete per owner review | Batch and expiry workflows delivered |
| 9.3 Accounting and compliance | In progress | Supplier accounting, journal entries, bank reconciliation and GST exports |
| 9.4 CRM and service | In progress | Customer timeline, follow-ups, quotes, draft invoice conversion and lead pipeline with quote and invoice links implemented locally. Loyalty and support remain. |
| 9.5 Customer communications | In progress | Consent, email campaigns, email and WhatsApp quote delivery and reminders implemented locally. Live WhatsApp verification and SMS delivery remain. |
| 9.6 Online commerce and logistics | In progress | Public storefront, cart, pending orders and warehouse fulfilment, manual courier tracking and COD reconciliation implemented locally. |
| 9.7 Outlets and franchise operations | Planned | Outlet access and reporting |
| 9.8 Industry modules | Planned | Scope and verify each module |
| 9.9 Mobile and business assistant | Planned | Mobile workflows and assistant actions |

Statuses cover the expansion scope above. Existing sales and inventory features
are already recorded in the feature comparison.
The expansion phases build on Kanakku's current invoicing and inventory
services. Payment rollout continues under Phase 8.

### Phase 9.2 receipt batches

Goods receipts can record an optional batch code and expiry date per purchase
order line. Split a delivery into separate receipts when one line contains
multiple batches. **Inventory → Received batches** supports batch, product
and SKU search and filters for expired batches and the next 30 days.
Reversed receipts remain visible in receipt history and are excluded from
the register. The register shows quantities received and remaining tracked quantities across
warehouses. New batch receipts are tracked from posting. Earlier receipts
retain their recorded labels and are shown as untracked because their batch
movements cannot be reconstructed. Dispatch uses the earliest eligible expiry
first and skips batches that expired before the dispatch date. Transfers carry
the batch identity. Partial returns restore batches in original allocation
order. Positive stocktakes are untracked and negative stocktakes consume
tracked stock in expiry order. The owner closed Phase 9.2 after the batch
workflows. Serial and IMEI tracking and manual batch selection for returns
remain in the backlog.

### Phase 9.3 sales and purchase ledgers

Reports links to the existing sales ledger and receipts and the new purchase
order ledger. The purchase ledger filters issued and cancelled orders by order
date, shows their totals separately, and offers a role-controlled CSV export.
These totals describe purchase orders. Supplier bills and bank reconciliation
are separate accounting work.

Reports also includes a sales general ledger with period debit and credit
totals for receivables, sales revenue, output GST, and payment methods.
It derives balances from issued documents and cash movement records.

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

This quantity ledger does not provide supplier returns, reservations,
lots/serials or unit conversions. Explicit sales dispatches now provide stock
outflows against issued invoices, as described below. No accounts-payable posting,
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
low-stock positions, movement quantities grouped by type and unit, and the stock
age snapshot described below. Quantities in different units are never combined or
converted.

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
are operational reports, not stock valuation, financial statements,
accounts-payable balances or profitability calculations.

Active business members can read reports. Owner/Admin/Manager can export five
datasets: purchase orders, outstanding goods, stock balances, stock aging and
stock movements. Exports preserve filters, contain an `as_of_utc` column, reject datasets
over 10,000 rows and escape spreadsheet-formula text cells. Numeric signed movement
quantities remain numeric. CSV data is materialized under the posting lock before
download; the lock is released before sending the response. Report and export
responses disable shared caching. All datasets and warehouse choices are scoped
to the current business. Foreign warehouses or invalid dates return validation
errors, without falling back to unfiltered data. Each main table is paginated at
25 rows; pagination preserves filter and other page parameters.

### Stock aging — AWS release, 2026-12-06

The current stock-age table replays the tenant's immutable movement ledger using
FIFO quantity layers. Receipt layers begin on the entered physical `received_on`
date and retain that age through transfers. Dispatch and negative stocktake
movements consume the oldest recorded layers; a dispatch reversal restores its
original layers. A receipt reversal removes its exact receipt layer. The page
shows 0–30, 31–60, 61–90 and over-90-day buckets.

Opening stock and positive stocktake quantities have no recorded physical age and
appear in `Unknown age`; the report does not invent a receipt date. If movement
replay does not equal the current balance, that warehouse/product position is
shown as `Needs reconciliation` rather than presenting misleading age buckets.
The report is a current snapshot; date filters do not reconstruct historical
balances. It reports quantity age only and does not calculate cost, valuation,
profitability, accounting entries or tax values. The slice uses the existing
immutable ledger and requires no schema migration. Commit `5a8ceb6` passed all
four [CI jobs](https://github.com/amalshaaji/kanakkupro/actions/runs/47681159000)
and is running in AWS image `kanakkupro:5a8ceb6`. The container is healthy;
public readiness returned `status: ok`, and the report route redirected an
anonymous request to sign-in. No authenticated production inventory was read or
changed. See [AWS stock-aging release evidence](evidence/aws-stock-aging-release-2026-12-06.json).

The reporting slice requires no schema migration. Local backend verification:
383 tests passed, one SDK test skipped and 115 subtests passed. Eight focused
report tests cover totals without join duplication, unit separation, business-day
boundaries, current-state semantics, role/tenant restrictions, CSV safety, export
limits and multi-page filtering. Payment activation remains deferred.
The combined browser suite passed 29 cases with 3 viewport-specific skips,
including owner CSV downloads, viewer export denial, pagination, accessibility
and narrow-screen checks. Ruff, Django checks, migration consistency and the
stylesheet build passed.

### Moving-average valuation — locally verified, 2026-12-07

The selected valuation method is per-warehouse moving weighted-average cost in
INR. Purchase receipts capture the issued purchase-order unit price; transfers
move the source warehouse's carrying value; dispatches record the removed value;
dispatch returns restore their original recorded value. Stocktakes may retain the
current average or explicitly set an average for the entire counted quantity.
Opening stock may be costed or left explicitly unvalued. Cost changes are
captured in immutable movement or adjustment records and update balances inside
the existing tenant transaction.

Existing balances and historical movements are deliberately left unvalued by the
additive migration. A reviewed stocktake with an explicit unit cost can establish
their valuation; the application never infers historical costs. When unvalued
quantity is combined with valued stock, the resulting warehouse position becomes
unvalued until it is explicitly recosted. The report and CSV label such positions
instead of presenting partial values as complete.

The operations page and controlled CSV add current warehouse/product quantity,
average cost, extended value and valued/unvalued status. This is an operational
estimate, not a general-ledger entry, tax calculation, statutory financial
statement or profitability report.

Apply `inventory.0005_moving_average_valuation` and
`inventory.0006_valuation_integrity` before serving this update. These migrations
add cost fields, widen stored average costs to accommodate paise rounding on tiny
quantities, and reject incomplete balance valuations. They change no existing
quantities or financial records and do not backfill historical costs. Once costed
postings exist, retain their schema and use forward fixes. Older application code
does not maintain these values and must not post inventory against this schema.

Quantities retain four decimal places, explicit unit costs accept six places up
to `999999999999.999999`, and extended values round half-up to two places. The
computed average is derived from the remaining carrying value. Outflows round
their removed value, with the final outflow consuming the exact remainder.
Transfers and dispatch returns retain that exact value rather than multiplying
the rounded average again. Receipt reversals remove current moving-average value;
they do not recreate a historical supplier-cost layer. A stocktake with no new
cost retains the carrying value of unchanged quantities and values quantity
differences at the current average. Entering a new cost explicitly revalues the
whole counted position, even when the quantity is unchanged. The permanent count
detail retains its unit cost and resulting value.

`check_stock` now checks balance average/value consistency, purchase receipt costs,
paired transfer values and exact dispatch-return values alongside its quantity
checks. It does not reconstruct a historical valuation or provide a general-ledger
reconciliation. Cost and quantity updates use one database write under the tenant
posting lock. Cost history remains append-only, and unknown stock mixed with
valued stock remains explicitly unvalued until a reviewed recosting.

Local verification and remaining release steps are recorded in
[valuation evidence](evidence/inventory-valuation-local-2026-12-07.json). This
update has not been pushed, checked in hosted CI or deployed to AWS.

The full PostgreSQL suite passed 510 tests and 170 subtests, with one optional
boto3 SDK check skipped. Both real logical and encrypted restore drills preserved
costed stock history. Twenty valuation tests cover value conservation, unknown
costs, rounding limits, recosting, audit rollback, current permissions, tenant
isolation, immutable costs and competing reviews. The desktop/mobile suite passed
37 cases, with three viewport-specific skips, including the cost-review/report/CSV
journey, automated accessibility and responsive checks. Both valuation screenshots
were visually inspected. Ruff, Django checks, migration consistency, applied review
schema, frontend build and diff whitespace checks passed.

## Invoice gross-margin reporting — locally verified, 2026-12-07

Open **Insights → Invoice gross margin** at `/reports/profitability/`. The page
provides original-invoice date, customer and item filters, current line detail and
a controlled CSV at `/reports/exports/profitability.csv`. Current active members
may read; Owner/Admin/Manager may export. Both views revalidate membership and
permissions under the existing tenant posting lock. Reads, filter choices,
corrections, dispatches and costs remain tenant-scoped. HTML and CSV disable shared
caching, exports materialize under the lock, and rows are capped at 10,000 before
download. Text cells receive spreadsheet-formula protection; signed numeric
margins remain numeric. Detail pages contain 25 rows and preserve filters.

Dates include both endpoints and select the **original invoice's issue date**.
All currently issued corrections and unreversed dispatches for those invoices are
included, even when their dates fall outside the selected period. This is a
current invoice-cohort estimate, not a posting-period or historical profit report.
Drafts and draft corrections are excluded. Payments do not affect this estimate.
Archived customers/items retain their history; detail/CSV names use issued snapshots.

Each original or debit-note line starts from its saved `taxable_amount`: revenue
after discounts and before GST. Issued credit lines subtract their saved amounts
and quantities from the exact source line, including credits against debit notes.
Separate subqueries prevent multiple credits/dispatches from multiplying sums.
Revenue and cost remain in INR; quantities in different units are never combined.

Product costs come from the immutable value removed by each active dispatch, not
current catalog prices, current stock averages or inferred historical costs. A
reversed dispatch contributes neither quantity nor cost. Missing movement legs,
unknown costs and quantity mismatches withhold margin. Zero recorded cost is valid;
negative margins and rounding residuals are retained. A fully credited, undispatched
product line may show zero revenue/cost/margin. A credit after dispatch does not
return goods automatically; the mismatch stays visible until the recorded physical
quantity agrees with the net invoice quantity. The existing whole-dispatch return
workflow remains unchanged; partial customer returns are still outside scope.

Margin is shown only for original product lines whose current net invoice quantity
exactly equals their unreversed dispatched quantity and whose cost records are
complete. Service costs are unavailable. Debit-note lines have revenue but no
supported linked dispatch workflow, so their margin is withheld. Summary totals
show selected revenue, covered revenue/cost/margin, and the count and revenue of
excluded lines. No covered lines means margin is **Unavailable**, not an assumed
zero. No operating expense, service/job cost, general-ledger or net-profit
calculation is introduced.

This reporting slice adds no migration or new dependency. Apply the preceding
valuation migrations `inventory.0005` and `inventory.0006` before serving the combined
update. Existing age/valuation pagination keys are now accepted by the shared URL
helper, alongside the new gross-margin pagination key.

Local verification and pending release steps are recorded in
[profitability evidence](evidence/invoice-gross-margin-local-2026-12-07.json).
Hosted CI and AWS release verification remain pending. No production record or
provider configuration was changed.

The full PostgreSQL suite passed 532 tests and 175 subtests, with one optional
boto3 SDK check skipped. All 21 profitability tests passed, covering corrections,
cost/quantity gaps, discount/rounding behavior, snapshot history, tenant isolation,
current permissions, CSV controls and bounded pagination/query counts. A separate
regression test verifies the existing stock age/valuation pagination keys. Real
logical and encrypted restore drills passed. The full desktop/mobile suite passed
37 cases with three viewport-specific skips, and both margin journeys passed again
after the final wording changes. Automated accessibility and reflow checks passed;
desktop/mobile screenshots were visually inspected. Ruff, Django, migration/schema,
frontend-build and diff checks passed.

## Personal business dashboards

Open **Insights → My dashboard** to choose cards for sales and receivables,
low stock, and invoice gross margin. Sales and low stock are shown by default.
Choices are saved for each member and business, including an empty selection.
Each card links to its underlying report or inventory view.

Apply `dashboard.0001_initial` before serving this update. The restore manifest
includes dashboard preferences. The platform overview remains in Django admin
for active, email-verified superadmins.

The combined release candidate passed 536 PostgreSQL tests and 175 subtests,
including logical and encrypted restore drills. One optional boto3 test was
skipped. The dashboard migration applied to the populated local review database,
and desktop and mobile checks verified that card choices persisted after signing
in again. Hosted CI and the AWS release remain pending.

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


## Opening stock and stocktake adjustments — 2026-12-05

Inventory now provides **Opening stock**, **Stocktake** and **Stock adjustments**.
Owners, Admins and Managers may post; Staff and Viewers may read the retained
records. All choices, reads and services are scoped to the active business, and
write services revalidate membership under the business lock.

Enter an active warehouse, an active product with a defined unit, its total
physical quantity and a required reason. Review the current balance, counted
quantity and signed change before confirming. The review does not write stock.
Confirmation validates the reviewed balance, revision and product unit inside
the posting transaction. Receipts, reversals, transfers and counts advance the revision, so
an intervening movement rejects an old review even if stock returns to the same
quantity. Start a new review and recheck the physical count in that case. Pause
physical movements while counting; the application does not lock the warehouse
while a person counts.

Opening stock must be positive and is permitted once per product/warehouse before
any movement or count history, including a previous zero-change stocktake. Setting
a reorder point alone does not prevent opening stock. Stocktakes can increase or
decrease stock, including counting down to zero. Quantities use exact decimals,
up to four places and the existing stock limit of 99999999999999.9999. Negative
counts and overflow are rejected. A matching count retains its document and audit
event without adding a zero-quantity movement.

Every posting retains the product name/unit, before/after quantities, reason,
actor and timestamp. Adjustments and linked movements are append-only in model
APIs and protected by PostgreSQL triggers. Correct a mistake with a new reviewed
stocktake; original records cannot be edited or deleted. Request keys prevent
repeat submissions and reject a different payload under an existing key. Balances,
revisions, documents, movements, audit events and request keys commit atomically.

History and existing operation reports/CSV exports include the new movement kinds.
Their business dates derive from the adjustment's posting timestamp. Zero-change
counts appear in adjustment history but have no movement to export. The operator
`check_stock` command validates each count's linked movement as well as balances.
Adjustment records and revisions are included in restore manifests and synthetic
logical/encrypted restore drills.

Apply `inventory.0003_stockadjustment_and_more` before serving this code. This is
an additive migration with a replacement movement-source constraint and an
append-only trigger for adjustment documents; existing balances/history are
preserved. After posting adjustments, use a forward fix rather than reversing
this migration or serving older code that cannot interpret adjustment movements.
Existing balance revisions begin at zero. Backdating, valuation,
accounting entries, supplier returns and automatic sales stock deductions remain
outside this slice. Payment setup remains deferred.


### Local verification

400 backend tests and 130 subtests passed; one optional SDK check was skipped.
The run included real logical and encrypted PostgreSQL restore drills with opening
stock, downward counts and a no-change count. The 17 focused adjustment tests cover
bounds, immutable documents, tenant/role isolation, duplicate commands, competing
counts/openings, stale balance revisions, unit changes after review and dated CSV
reporting. The full browser suite passed 31 cases with three viewport-specific
skips; the two new stock journeys passed again on desktop/mobile after the final
unit-change safeguard. Accessibility and reflow checks passed, and the review
screens were visually inspected at both sizes. Ruff, Django checks, migration
consistency, synthetic production checks, frontend build and diff checks passed.
See [local evidence](evidence/stock-adjustments-local-2026-12-05.json).
These changes have not been committed, pushed or deployed.

### Existing live release recheck — 2026-12-05

Read-only checks confirmed the existing `c609546` deployment remains live. Startup
logs now confirm deployment checks, migration application, cache-table setup and
pending-migration verification completed. No error-level log entries were returned
in the queried window. Initial HTTP requests timed out; repeat requests returned
200 for both health endpoints and sign-in, and 302 for anonymous Inventory access.
Authenticated production workflows remain unchecked; signed-in write journeys
were tested only with synthetic local data. This closes the previously unavailable
migration/log evidence for the existing release, not deployment of stock adjustments.
See [release recheck evidence](evidence/phase9-release-recheck-2026-12-05.json).


## Invoice-linked sales dispatches — 2026-12-05

The product owner chose physical dispatch as the point where a sale reduces
warehouse stock. Open an issued ordinary invoice and choose **Dispatch goods**.
Owner/Admin/Manager may post and reverse; all active members may read invoice
progress, dispatch records and **Inventory → Sales dispatches**. Permissions and
current business membership are rechecked inside each write transaction.

Each dispatch selects one active warehouse, a physical dispatch date, a required
shipment reference, optional notes and up to 100 invoice product lines. Confirm
that the entered goods have physically left that warehouse. Dispatch dates range
from the invoice date through the business's current date. Lines use exact
quantities with at most four decimal places, bounded by 9999999999.9999.
Services are excluded. Products must be active, have defined units and match the
issued invoice's saved units. Existing issued invoices are supported when those
catalog and unit checks pass; there is no historical stock backfill or unit
conversion. Credit/debit notes themselves cannot be dispatched in this slice.

For each original invoice line, the remaining quantity is the original quantity
minus issued credit-note quantities against that line, minus quantities on
unreversed dispatches. Draft credits are ignored. Separate subqueries avoid
multiplying credit/dispatch totals. Dispatches across different warehouses share
that invoice-line limit. A negative remainder after a later credit displays zero
and prevents further dispatch. Financial credits do not imply a physical return.
Additional goods described only on debit notes need a separately scoped workflow.

Posting locks the business before related records, rechecks remaining invoice
quantities and stock, and deducts all lines atomically. Repeated product lines
share the same live balance; any shortage rolls back the entire document. Every
posting advances stock revisions, invalidating older stocktake reviews. Duplicate
request keys replay the original result; changed payloads fail. A shipment
reference is normalized uppercase and reserved per invoice even after reversal.
No shipment booking, external notification or payment is performed.

Dispatch headers and lines preserve the invoice relation, product name at posting,
unit, quantity, actor and timestamps. Names and selling prices may change later;
posted history stays unchanged. Catalog type/unit changes are blocked after any
issued sales document, purchase order or stock setup. An unissued non-credit
document with changed catalog units must be edited and reviewed before issue.
Catalog changes, issuance and stock posting serialize under the business lock.

A reversal restores **every** quantity on one dispatch to its original warehouse.
It requires a reason and explicit confirmation that all goods are physically back.
The original warehouse must be active; restore an archived warehouse first.
Archived products can be returned with their original units. Stock overflow rolls
back the whole reversal. One immutable reversal document and matching positive
movements retain the original posting; retries cannot restore stock twice. The
invoice's remaining quantity reopens only to the extent allowed by its credits.
Partial customer returns, exchanges, fulfillment reservations and automatic
credit-note stock returns remain outside this slice.

PostgreSQL triggers reject updates/deletes on dispatches, dispatch lines and
reversals, and validate invoice/warehouse/line ownership and linked movement
quantities. The service layer enforces current permission, dates, aggregate
invoice limits and stock availability. This remains shared-schema tenant scoping
with integrity defenses, not row-level security.

Invoices show product-level invoiced/credited/dispatched/remaining quantities and
recent dispatch links. The paginated dispatch directory supports reference,
invoice/customer and warehouse filters. Movement history, operational reports and
CSV exports include dispatch and reversal entries, using each document's posting
time in the business timezone. Invoice dates and physical dispatch dates do not
backdate movement-report postings. Financial totals and PDF snapshots are unchanged.
`check_stock` verifies dispatch/reversal legs, and restore manifests include all
three new document tables.

Apply `inventory.0004_salesdispatch_salesdispatchline_and_more` after the opening-
stock migration, before serving this code. It adds the dispatch tables/relation,
replaces the movement-source constraint and installs append-only/scope triggers;
it preserves existing balances and movements. Once dispatches have been posted,
retain this schema and use forward fixes; older code cannot interpret the new
movement kinds. Payment setup remains deferred. No production deployment or
stock posting has been performed for this local implementation.


### Sales dispatch verification

425 backend tests and 153 subtests passed, with one optional SDK check skipped.
All 25 dispatch-focused tests passed, covering partial quantities, exact bounds,
credit-aware limits, shared-product stock, duplicate keys/references, current
permissions, cross-business reads/writes, stale catalog units, database ownership
and immutability guards, audit rollback, concurrent dispatches/reversals and
business-day report/export boundaries. Real logical and encrypted restore drills
preserved active and reversed dispatches, quantities and append-only protection.

The full desktop/mobile browser suite passed 33 cases, with three viewport-specific
skips. Both new dispatch journeys passed again after the final timezone-display
correction. Automated accessibility, narrow reflow and existing invoice/PDF,
purchasing, stocktake, transfer and report journeys passed. Dispatch detail,
progress and history screens were visually inspected. Ruff, Django checks,
migration consistency, synthetic production checks, frontend build and diff checks
passed. See [sales dispatch evidence](evidence/sales-dispatch-local-2026-12-05.json).
The opening-stock and dispatch updates remain local and await a release.

### WhatsApp quotes and reminders

Set the `TWILIO_WHATSAPP_*` values in the environment and enable
`WHATSAPP_ENABLED` after configuring the sender. Use an approved WhatsApp sender
and approved Twilio Content templates. Store the Twilio authentication token
in the deployment's secret store. Use E.164 numbers for the sender, operator
test recipient, and customers, such as `+919876543210`.

Quote and reminder templates take variables in this order:

1. Workspace name.
2. Quote title or invoice number.
3. Quoted total or outstanding balance with currency.
4. Quote valid-through date or invoice due date.
5. Signed token in a URL button pointing to
   `https://<public-host>/customers/whatsapp/message/{{5}}/`.

For quotes, label the URL button so customers can find both the quote and
WhatsApp preferences. For reminders, label it for WhatsApp preferences. The
separate operator test template takes no variables. A platform staff user
with workspace owner or admin access can use **Send WhatsApp test** in
Customers. The operation uses the configured operator's test number.
The timeline's **Refresh status** action queries the provider for delivery
confirmation. An unconfirmed attempt stays in the history.
