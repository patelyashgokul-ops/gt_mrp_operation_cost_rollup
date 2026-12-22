# Manufacturing Operation Cost Rollup

Golok Technology · Odoo 20 Community · 20.0.3.0.0 · OPL-1 · USD 139  
Support patelyash.gokul@gmail.com

Install alongside Manufacturing. Assign Manufacturing Cost Analyst for calculation and evidence entry or Manufacturing Cost Manager for configuration. Existing Manufacturing access is separately required for its menus and work center selection. Neither financial group grants operational access. Operators retain Odoo's own native permissions.

## Configure before confirming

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

- Detailed costing assumes one machine per work order. Use the union of productive and optionally performance intervals. Calendar losses remain visible as exclusions. Open intervals use transaction time and flag a gap. Overlapping work orders at a common center may indicate copied evidence. The later conflicting conversion is withheld. Mark ambiguous multi-machine batches in Batch Policies.
- The active profile determines actual method. Select the approved rate at the first eligible timer or supplemental start in UTC. Boundaries are inclusive through the last day. Crossing a boundary leaves the first rate provisional. Person-hours sum supplemental intervals. Optional crew estimates apply only without entries. The rate's fixed charge applies once per separately timed operation. A batch fee applies once to the original MO.
- Native mode uses Odoo current operation cost, with the completed hourly snapshot when available. A live work center price is an estimate. Detailed mode shows native cost only for comparison. Manually edited Odoo timers and automatically generated durations cannot always be distinguished from live timer records.
- Only posted moves count. The optional Community stock accounting adapter takes the negative of the signed company-currency movement value once, including valid valued zeros. This is the attributed movement value as of calculation. Direct returns must reverse locations and product. Without valuation, optional current company cost is explicitly estimated. Unknown amounts are omitted. No confirmation estimate is used as consumption-time evidence.
- Actual money rounds once per posted material, machine, labour, native or individual overhead charge at company currency precision. Unit price divides their sum by net posted primary output in the original unit. Raw hours and normalized quantities retain precision. Estimated components and verified components can sum to less than the known subtotal when other charges are provisional.
- Output records show movement evidence only. An open batch has unresolved WIP. No chain unit cost appears until every member is complete with positive output and no gaps. Review the per-order breakdown for closed and open work. No unsupported WIP split is inferred. By-products, scrap disposition, nested reversals and unbuilds require review. Inconsistent group identities reject replacement of the previous snapshot.
- Setup plus cleanup and residual execution minutes are recorded for new plans. Older captures are never reconstructed. An actual batch policy added after confirmation leaves the planned fee unchanged. No journal, valuation, attendance or operational write is performed by the calculation.



## Review costs and exceptions

In Cost Control → Configuration → Cost Thresholds, create one record per company. The planned batch fee applies once to future confirmations. Enter the actual fee separately through Batch Policies on the original rollup. Enable each warning and critical pair as needed. All limits default to disabled. Enabled checks use OR and inclusive boundaries on positive overruns. A profile override replaces the company conversion thresholds for that center. The manufacturing warning combines all triggered rules and uses the highest severity. Changes apply on explicit calculation and freshness checks.

Use Calculate Actual Cost on an original or new working revision. Older actual runs need recalculation for review. The comparison uses net posted output over original production quantity. Materials use normalized quantity. Machine and person time retain setup and cleanup once and scale execution minutes. Fixed charges remain once per planned operation or original batch. This allocation applies to the entire closed scope, including a closed order with reduced output. Open WIP, missing historical splits on changed volumes and ambiguous matching suppress the comparison.

Positive differences are unfavorable. For compatible lines, time, efficiency or usage equals the change in quantity times frozen rate. Rate or price equals the extended posted amount less actual quantity at the frozen rate. Effective rates include Phase 2 source rounding. The two components explain the line. Sum only Difference across lines. Native and fixed amounts use aggregate differences. Same-product demand uses weighted original price. Only replacement on the original move with no surviving original consumption supports substitution. A separate unmatched product is unplanned. Rates and percentages with no denominator are unavailable. Read split, quality, has_unit and reconciled before using numeric fields. Unit variance uses unrounded extended amounts over net output. Reconciliation uses company currency is_zero on original, actual, component and verified plus estimated totals. There is no balancing charge.

Submit reconciled costs for review. Managers use Exceptions to assign themselves, document permitted conditions and correct blocking issues through the original sources. Reject with a reason before recalculating a pending review. Each approval requires a reason. A manager must enable each estimated source type in company settings and acknowledge the resulting issues. Acknowledgment never changes source quality. Decisions use text evidence and private review logs. No attachments or chatter are required.

The batch review includes all backorders. Review MO on a completed verified member records a local check of its charges only. A separate financial approval of part of a split batch is unavailable because no independent frozen local estimate exists. The final consolidated approval requires all members complete. Unsplit orders have individual approval.

Use Check Source Freshness to compare to current evidence on demand. Submitting and approving repeat this check. Failed transitions roll back, including log writes. Use the explicit check to persist a divergence flag. Approved amounts remain frozen. Create Cost Revision on the effective approval and give a reason. Calculate, submit and approve separately. For reporting filter on effective = True, select one company and currency, and use one rollup per production_key. Do not sum revisions, operation cumulative totals or member charges alongside batch totals. Cost permissions cover this add-on only. Administrators with unrestricted SQL and independent native Odoo permissions are outside this boundary.
