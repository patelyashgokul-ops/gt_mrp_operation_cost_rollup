# Manufacturing Operation Cost Rollup

Golok Technology · Odoo 20 Community · 20.0.5.0.0 · OPL-1 · USD 139  
Support patelyash.gokul@gmail.com

Install alongside Manufacturing. Assign Manufacturing Cost Analyst for calculation and evidence entry or Manufacturing Cost Manager for configuration. Existing Manufacturing access is separately required for its menus and work center selection. Neither financial group grants operational access. Operators retain Odoo's own native permissions.

## Configure before confirming

For routed bills of materials, enable Work Orders in Manufacturing settings and verify that the user can see the Work Orders tab. Set a work center on each operation. The analytical roles do not enable routing or change Manufacturing settings.

1. Open Manufacturing → Cost Control → Configuration → Work Center Cost Profiles. Save one active profile per company and center. Archive and replace to change its scope or method.
2. Native uses the work order's expected operation amount exclusively. Detailed replaces that amount. Open Cost Rates & Versions for a detailed profile. Enter all rates, including explicit zeros, verify, save and approve. Approved dates and amounts are permanent. Use finite inclusive windows for scheduled changes. To replace an open-ended schedule archive the profile and configure a successor.
3. The reference is the planned work order start in UTC, then MO start, then confirmation time. A scheduled finish or continuous expected duration crossing the approved window flags review. An unscheduled operation has no known future calendar breaks.
4. Confirm the MO normally. Open Cost Rollup or Manufacturing Cost Rollups to inspect the frozen estimate and source evidence. Incomplete estimates suppress totals. No automatic recalculation or historical backfill occurs.

## Reading an estimate

Detailed planning assumes one machine and an explicitly configured crew for the full expected minutes. Person-hours equal machine hours times operators. Hourly overhead uses the selected hours plus one fixed amount per operation. Material demand uses company standard cost converted to the move unit. All materials stay at order level. Unverified native and product zeros are gaps. Detailed zeros require explicit confirmation. Missing amounts in Odoo float storage may read as zero through ORM, so check complete and line issue before consuming numbers. Evidence JSON omits missing amounts. Currency widgets round for display only. Raw calculations retain float precision and unit cost divides the unrounded total by planned output in its order unit.

The evidence tab stores source model, key, display identity, timestamp and snapshot data. Live references may clear on source deletion. Fingerprints identify captured content and are not digital signatures.


## Calculate costs after confirmation

Open Manufacturing → Cost Control. Use the original confirmation rollup throughout production, including splits. The costing roles grant company-scoped access to analytical records. The calculation also requires access to every manufacturing order in the batch and its operational inputs.

1. Managers may add a Batch Policy for the original rollup. The newest instruction replaces the whole prior instruction. By default no fixed batch fee applies and both estimates are disabled. The policy can exclude performance losses or flag unresolved machine identity. The batch fee is an actual management allocation. It never alters the original estimate.
2. Enter Supplemental Labour using a stable operator identifier and completed interval per person. Include the evidence reference. An operator cannot have overlapping intervals in one company. Managers can void and re-enter an interval. Author and change metadata stay on the original. Odoo timer users do not prove attendance. Check the completeness of your timesheets before relying on the labour subtotal.
3. On the original rollup use Calculate Actual Cost. Inspect Data Quality and Cost Sources. Recalculate after corrections, returns, updated valuations or production changes. The timestamp is a snapshot. A changed fingerprint is reported on recalculation. Use Check Source Freshness before a review.
4. Read the combined subtotal alongside calculation quality. Operation overhead is included in conversion. Direct materials are included in operation totals and also shown in the material breakdown. Manufacturing cost adds material once, conversion once and the batch fee once. Cumulative values follow backorder number, work order sequence and ID for display. They imply no routing dependency.

## Calculation policies

- Detailed costing assumes one machine per work order. Use the union of productive and optionally performance intervals. Calendar losses remain visible as exclusions. Open intervals use calculation time and flag a gap. A timer ending in the future blocks final costing. Overlapping work orders at a common center may indicate copied evidence. The later conflicting conversion is withheld. Mark ambiguous multi-machine batches in Batch Policies.
- The active profile determines actual method. Select the approved rate at the first eligible timer or supplemental start in UTC. Boundaries are inclusive through the last day. Crossing a boundary leaves the first rate provisional. Person-hours sum supplemental intervals. Optional crew estimates apply only without entries. The rate's fixed charge applies once per separately timed operation. A batch fee applies once to the original MO.
- Native mode uses Odoo current operation cost, with the completed hourly snapshot when available. A live work center price is an estimate. Detailed mode shows native cost only for comparison. Manually edited Odoo timers and automatically generated durations cannot always be distinguished from live timer records.
- Only posted moves count. The optional Community stock accounting adapter takes the negative of the signed company-currency movement value once, including valid valued zeros. This is the attributed movement value as of calculation. Direct returns must reverse locations and product. Without valuation, optional current company cost is explicitly estimated. Unknown amounts are omitted. No confirmation estimate is used as consumption-time evidence.
- Actual money rounds once per posted material, machine, labour, native or individual overhead charge at company currency precision. Unit price divides their sum by net posted primary output in the original unit. Raw hours and normalized quantities retain precision. Estimated components and verified components can sum to less than the known subtotal when other charges are provisional.
- Output records show movement evidence only. An open batch has unresolved WIP. No chain unit cost appears until every member is complete with positive output and no gaps. Review the per-order breakdown for closed and open work. No unsupported WIP split is inferred. By-products, scrap disposition, nested reversals and unbuilds require review. Inconsistent group identities reject replacement of the previous snapshot.
- Setup plus cleanup and residual execution minutes are recorded for new plans. Older captures are never reconstructed. An actual batch policy added after confirmation leaves the planned fee unchanged. No journal, valuation, attendance or operational write is performed by the calculation.



## Review costs and exceptions

In Cost Control → Configuration → Cost Thresholds, create one record per company. The planned batch fee applies once to future confirmations. Enter the actual fee separately through Batch Policies on the original rollup. Enable each warning and critical pair as needed. All limits default to disabled. Enabled checks use OR and inclusive boundaries on positive overruns. A profile override replaces the company conversion thresholds for that center. The manufacturing warning combines all triggered rules and uses the highest severity. Changes apply on explicit calculation and freshness checks.

Use Calculate Actual Cost on an original or new working revision. Older actual runs need recalculation for review. The comparison uses net posted output over original production quantity. Materials use normalized quantity. Machine and person time retain setup and cleanup once and scale execution minutes. Fixed charges remain once per planned operation or original batch. This allocation applies to the entire closed scope, including a closed order with reduced output. Open WIP, missing historical splits on changed volumes and ambiguous matching suppress the comparison.

Positive differences are unfavorable. For compatible lines, time, efficiency or usage equals the change in quantity times frozen rate. Rate or price equals the extended posted amount less actual quantity at the frozen rate. Effective rates include source rounding. The two components explain the line. Sum only Difference across lines. Native and fixed amounts use aggregate differences. Same-product demand uses weighted original price. Only replacement on the original move with no surviving original consumption supports substitution. A separate unmatched product is unplanned. Rates and percentages with no denominator are unavailable. Read split, quality, has_unit and reconciled before using numeric fields. Unit variance uses unrounded extended amounts over net output. Reconciliation uses company currency is_zero on original, actual, component and verified plus estimated totals. There is no balancing charge.

Submit reconciled costs for review. Managers use Exceptions to assign themselves, document permitted conditions and correct blocking issues through the original sources. Reject with a reason before recalculating a pending review. Each approval requires a reason. A manager must enable each estimated source type in company settings and acknowledge the resulting issues. Acknowledgment never changes source quality. Decisions use text evidence and private review logs. No attachments or chatter are required.

The batch review includes all backorders. On Production & Backorders, use Submit MO for a completed, verified member. A manager can Reject MO or Approve MO with a reason. The permanent member event records its own actual charges, unit cost, output, source evidence and batch baseline reference. It makes no claim about a local planned variance. Local approval never activates the batch. Resolve a pending member decision before batch submission or recalculation. Changed member evidence retires its prior approval on recalculation, even if later corrected back to the old amount. Unchanged approvals remain visible while other members finish. The final consolidated approval requires all members complete. Unsplit orders have individual approval.

Use Check Source Freshness to compare to current evidence on demand. Submitting and approving repeat this check. Failed transitions roll back, including log writes. Use the explicit check to persist a divergence flag. Approved amounts remain frozen. Create Cost Revision on the effective approval and give a reason. Calculate, submit and approve separately. For reporting filter on effective = True, select one company and currency, and use one rollup per production_key. Do not sum revisions, operation cumulative totals or member charges alongside batch totals. Cost permissions cover this add-on only. Administrators with unrestricted SQL and independent native Odoo permissions are outside this boundary.

## Manufacturing Cost Intelligence

This module provides management costing analysis. It does not modify Odoo inventory valuation, post accounting entries or automatically change product costs.

Upgrade the add-on after installing the Community base_report_wkhtmltox engine and making wkhtmltopdf available to the Odoo service. Keep the server report URL reachable from that service. Manufacturing users need Manufacturing Cost Analyst to inspect records and Manufacturing Cost Manager to decide reviews. Export also requires native Odoo export rights.

Open Manufacturing → Cost Control → Cost Overview. Select one active company. The default shows verified approvals in that company's currency. Management estimates are a separate selection. Product limits both financial results and queues. Work center limits only operation and conversion analysis. Batch costs and materials always retain their whole scope. Refresh reads the ledger without checking sources. Run Check Source Freshness on the record for an explicit comparison.

### Periods and revisions

Original batches include the one effective approval per original MO, either a standalone MO or a complete consolidated chain. Unapproved chains contribute nothing. Standalone MOs excludes consolidated approvals. Individual backorder approvals under Production & Backorders and Review History have actual charges but no independent comparable baseline. They never contribute additional financial totals.

Production end is the latest completed member timestamp, interpreted in the user's time zone. The upgrade initializes older snapshots from linked completed orders. A revision inherits the prior production end. A later approval can change an earlier period's figures. This view cannot reconstruct historical as-of balances. The baseline time records confirmation, calculation time records the working calculation and approval time identifies a specific decision. View historical revisions through Revisions. Revision delta compares successive costs. Operational variance compares the selected cost to its comparable plan.

The quality panel and attention list cover all dates for the selected company and product. Working records include drafts through pending decisions. Open issues include assigned and reopened issues. Counts overlap. Staleness belongs to working calculations. Source divergence flags an approved snapshot while keeping its amount. Checked time reflects calculation or the last explicit check. Refresh time only indicates when the dashboard queried the ledger.

### Reading the analyses

Positive net variance is unfavorable. Negative variance is favorable and does not measure cash recovery. Gross values separately sum positive and negative comparisons. Weighted percentage is 100 times total difference divided by total comparable estimate. Product unit costs divide each product's total by completed output converted to a compatible unit. A missing denominator displays N/A.

Select a card or chart row for the matching records. View all opens native analysis. A split variance row contributes its usage and rate differences separately in the chart. Both open the same underlying comparison. The operation ranking groups conversion by operation name and excludes materials and batch overhead. Hours are available for split detailed comparisons only. Native amounts remain a separate component. Use native list export for authorized rows. Avoid adding exported revisions or cumulative operation values.

Print Manufacturing Cost Rollup or Manufacturing Cost Variance Analysis from the selected rollup. Draft, estimated and historical labels describe the selected record. Financial values and decisions come from the stored ledger. Related display names, branding, currency formatting and production status may reflect current master data. The reports do not create persistent PDF attachments.

## Installation and data safety

This application provides management analysis. It does not revalue inventory, post journal entries or update product standard prices. Manufacturing can finish before financial approval. Joint-product allocation, subcontract settlement and recursive BoM simulation are outside its scope.

1. Back up the database and filestore together. Test the restore in isolation. Copy this folder to the configured custom addons path, restart Odoo, update the Apps list and install Manufacturing Operation Cost Rollup. Odoo resolves mrp and base_report_wkhtmltox. Verify the server's wkhtmltopdf installation with a sample print.
2. Check whether the Community stock_account module already provides signed move values. Installing this application alone does not supply those values. Discuss any accounting configuration changes with the accounting administrator. Do not enable a valuation system just to clear an exception.
3. Rehearse upgrades on a restored copy. Compare frozen estimates, historical approvals, exceptions, production quantities and current totals before and after using Apps → Upgrade. Uninstalling can delete the analytical ledger including approvals, evidence and rates. Reinstalling cannot recover the deleted history or recapture earlier confirmations.

## Support checklist

| Symptom | What to check |
| --- | --- |
| Missing plan or rates | Check the company, active profile and approved window at planned start before confirming a new test order. An incomplete original stays incomplete. |
| Missing labour | Check completed Supplemental Labour intervals, operator spelling, overlap and void status. Machine time alone cannot establish attendance. |
| Estimated materials | Inspect the posted component move, signed value, quantity and currency. Check the batch reference permission. Current prices remain estimates. |
| Estimate stays unchanged | The confirmation evidence is frozen. Use a new order in a test database to see a changed plan. |
| Unit cost unavailable | Verify net posted output, all members, open timers, WIP and unresolved sources. Never divide the incurred subtotal by partial output. |
| Backorder needs consolidation | Open the original batch, verify its production group and reconcile each member before approval. |
| Approval unavailable | Check manager rights, submission state, blocking exceptions and documented acknowledgments. Correct unsupported data at its source. |
| Stale calculation | Check source changes and policies, reject a pending review with a reason, then recalculate and resubmit. |
| Approved figures locked | Preserve the signed decision. A manager can use Create Cost Revision on the effective approval, document why and review the new calculation separately. |
| Dashboard differs | Check production period, company, quality and effective approval. Working records appear in queues. |
| Stock valuation unchanged | Analytical charges have no inventory or journal posting step. |
| Company totals separate | Select the active company and its reporting currency. Avoid summing unrelated export scopes. |
| Access denied | Confirm both financial role and Manufacturing access, enabled companies and source permissions. |

To reproduce safely, use an isolated test database with outgoing mail and integrations disabled. Create a test product, component, work center and approved rate. Confirm one order, record times and consumption, complete it and compare Cost Sources with the posted records. Send Golok Technology the version, role, steps and redacted expected and observed amounts at patelyash.gokul@gmail.com. Exclude passwords, database copies and personal records.
