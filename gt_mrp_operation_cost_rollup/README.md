# Manufacturing Operation Cost Rollup

Golok Technology · Odoo 20 Community · 20.0.2.0.0 · OPL-1 · USD 139  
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
3. On the original rollup use Calculate Actual Cost. Inspect Data Quality and Cost Sources. Recalculate after corrections, returns, updated valuations or production changes. The timestamp is a snapshot. A changed fingerprint is reported on recalculation. There is no live refresh or approval.
4. Read the combined subtotal alongside calculation quality. Operation overhead is included in conversion. Direct materials are included in operation totals and also shown in the material breakdown. Manufacturing cost adds material once, conversion once and the batch fee once. Cumulative values follow backorder number, work order sequence and ID for display. They imply no routing dependency.

## Calculation policies

- Detailed costing assumes one machine per work order. Use the union of productive and optionally performance intervals. Calendar losses remain visible as exclusions. Open intervals use transaction time and flag a gap. Overlapping work orders at a common center may indicate copied evidence. The later conflicting conversion is withheld. Mark ambiguous multi-machine batches in Batch Policies.
- The active profile determines actual method. Select the approved rate at the first eligible timer or supplemental start in UTC. Boundaries are inclusive through the last day. Crossing a boundary leaves the first rate provisional. Person-hours sum supplemental intervals. Optional crew estimates apply only without entries. The rate's fixed charge applies once per separately timed operation. A batch fee applies once to the original MO.
- Native mode uses Odoo current operation cost, with the completed hourly snapshot when available. A live work center price is an estimate. Detailed mode shows native cost only for comparison. Manually edited Odoo timers and automatically generated durations cannot always be distinguished from live timer records.
- Only posted moves count. The optional Community stock accounting adapter takes the negative of the signed company-currency movement value once, including valid valued zeros. This is the attributed movement value as of calculation. Direct returns must reverse locations and product. Without valuation, optional current company cost is explicitly estimated. Unknown amounts are omitted. No confirmation estimate is used as consumption-time evidence.
- Actual money rounds once per posted material, machine, labour, native or individual overhead charge at company currency precision. Unit price divides their sum by net posted primary output in the original unit. Raw hours and normalized quantities retain precision. Estimated components and verified components can sum to less than the known subtotal when other charges are provisional.
- Output records show movement evidence only. An open batch has unresolved WIP. No chain unit cost appears until every member is complete with positive output and no gaps. Review the per-order breakdown for closed and open work. No unsupported WIP split is inferred. By-products, scrap disposition, nested reversals and unbuilds require review. Inconsistent group identities reject replacement of the previous snapshot.
- Setup plus cleanup and residual execution minutes are recorded for new plans. Older captures are never reconstructed. A policy added after confirmation creates no planned fixed batch amount. No journal, valuation, attendance or operational write is performed by the calculation.

