# Manufacturing Operation Cost Rollup

Golok Technology · Odoo 20 Community · 20.0.1.0.0 · OPL-1 · USD 139  
Support patelyash.gokul@gmail.com

Install alongside Manufacturing. Assign Manufacturing Cost Analyst for read access or Manufacturing Cost Manager for configuration. Existing Manufacturing access is separately required for its menus and work center selection. Neither financial group grants operational access. Operators retain Odoo's own native permissions.

## Configure before confirming

1. Open Manufacturing → Cost Control → Configuration → Work Center Cost Profiles. Save one active profile per company and center. Archive and replace to change its scope or method.
2. Native uses the work order's expected operation amount exclusively. Detailed replaces that amount. Open Cost Rates & Versions for a detailed profile. Enter all rates, including explicit zeros, verify, save and approve. Approved dates and amounts are permanent. Use finite inclusive windows for scheduled changes. To replace an open-ended schedule archive the profile and configure a successor.
3. The reference is the planned work order start in UTC, then MO start, then confirmation time. A scheduled finish or continuous expected duration crossing the approved window flags review. An unscheduled operation has no known future calendar breaks.
4. Confirm the MO normally. Open Cost Rollup or Manufacturing Cost Rollups to inspect the frozen estimate and source evidence. Incomplete estimates suppress totals. No automatic recalculation or historical backfill occurs.

## Reading an estimate

Detailed planning assumes one machine and an explicitly configured crew for the full expected minutes. Person-hours equal machine hours times operators. Hourly overhead uses the selected hours plus one fixed amount per operation. Material demand uses company standard cost converted to the move unit. All materials stay at order level. Unverified native and product zeros are gaps. Detailed zeros require explicit confirmation. Missing amounts in Odoo float storage may read as zero through ORM, so check complete and line issue before consuming numbers. Evidence JSON omits missing amounts. Currency widgets round for display only. Raw calculations retain float precision and unit cost divides the unrounded total by planned output in its order unit.

The evidence tab stores source model, key, display identity, timestamp and snapshot data. Live references may clear on source deletion. Fingerprints identify captured content and are not digital signatures.

## Scope

Management estimates only. No inventory, valuation, price or journal updates. Phase 2 reserves verified time, actual materials, labeled fallbacks, duplicate controls, partials, cumulative costs and backorder reconciliation. Phase 3 reserves comparable quantities, rate/time and usage/price variances, exceptions, review, locking, revisions and retrospective estimates. Joint outputs, by-products, subcontracting and ambiguous carryover need resolution before approval. Phase 4 reserves overview, pivots, charts, drill-down and PDF. Phase 5 reserves full regression, browser validation, installation lifecycle and release work.
