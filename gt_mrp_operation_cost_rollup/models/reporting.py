from datetime import date

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .control import PREFIX
from .cost_profile import ANALYST


def ratio(value, denominator):
    return value / denominator if denominator else None


def totals(rows):
    plan = sum(r.comparable for r in rows)
    actual = sum(r.known_cost for r in rows)
    return {
        "original": sum(r.amount for r in rows),
        "plan": plan,
        "actual": actual,
        "net": actual - plan,
        "percent": ratio(100 * (actual - plan), plan),
        "plus": sum(max(0, r.variance) for r in rows),
        "minus": sum(min(0, r.variance) for r in rows),
    }


def bucket(label, rows, **values):
    return dict(label=label, ids=rows.ids, model=rows._name, **values)


class Reporting(models.Model):
    _inherit = PREFIX + "rollup"

    # Only calculation triggers capture. Editing an MO cannot shift a historical period.
    production_end = fields.Datetime(
        compute="_capture_end", store=True, index=True, recursive=True
    )
    previous_cost = fields.Float(
        "Previous approved cost",
        related="previous_id.known_cost",
        aggregator=None,
        compute_sudo=False,
    )
    previous_plan = fields.Float(
        "Previous comparable estimate",
        related="previous_id.comparable",
        aggregator=None,
        compute_sudo=False,
    )
    previous_unit = fields.Float(
        "Previous unit cost",
        related="previous_id.actual_unit",
        aggregator=None,
        compute_sudo=False,
    )
    previous_date = fields.Datetime(
        "Previous approval date", related="previous_id.approved_at", compute_sudo=False
    )
    previous_reviewer = fields.Many2one(
        "res.users",
        "Previous reviewer",
        related="previous_id.approved_by",
        compute_sudo=False,
    )
    submitted_at = fields.Datetime(compute="_review_info")
    submitted_by = fields.Many2one("res.users", compute="_review_info")
    checked_at = fields.Datetime(compute="_review_info")
    open_issues = fields.Integer(compute="_review_info")

    @api.depends("calculated_at", "previous_id.production_end")
    def _capture_end(self):
        for r in self:
            members = r.actual_order_ids.production_id
            r.production_end = r.previous_id.production_end or (
                max(members.mapped("date_finished"))
                if members
                and all(m.state == "done" and m.date_finished for m in members)
                else False
            )

    @api.depends("log_ids", "exception_ids.status", "calculated_at")
    def _review_info(self):
        for r in self:
            events = r.log_ids.sorted("id")
            submitted = events.filtered(lambda e: e.name == "Review submitted")[-1:]
            checked = events.filtered(
                lambda e: e.name in ("Inputs checked", "Stale calculation")
            )[-1:]
            r.checked_at = (
                max(checked.stamp or r.calculated_at, r.calculated_at)
                if r.calculated_at
                else False
            )
            r.submitted_at = submitted.stamp
            r.submitted_by = submitted.actor
            r.open_issues = len(r.exception_ids.filtered_domain(OPEN))

    def _guard_reporting(self):
        if not self.env.user.has_group(ANALYST):
            raise AccessError("Cost analyst access required.")
        self.check_access("read")
        self.env["mrp.production"].check_access("read")
        self.production_id.check_access("read")
        self.actual_order_ids.production_id.check_access("read")
        if any(
            not r.production_id or r.company_id not in self.env.companies for r in self
        ):
            raise AccessError("Production scope unavailable.")

    @api.model
    def cost_overview(self, filters):
        self._guard_reporting()
        if type(filters) != dict or filters.keys() - {
            "company",
            "product",
            "center",
            "start",
            "end",
            "scope",
            "quality",
        }:
            raise ValidationError("Invalid filters.")
        cid = filters.get("company", self.env.company.id)
        if type(cid) != int or cid not in self.env.companies.ids:
            raise AccessError("Company unavailable.")
        company = self.env["res.company"].browse(cid)
        scope = filters.get("scope", "canonical")
        quality = filters.get("quality", "verified")
        if scope not in ("canonical", "individual") or quality not in (
            "verified",
            "estimated",
        ):
            raise ValidationError("Invalid reporting selection.")
        try:
            start, end = (date.fromisoformat(filters[k]) for k in ("start", "end"))
        except (KeyError, TypeError, ValueError):
            raise ValidationError("Choose valid production dates.") from None
        if not 0 <= (end - start).days <= 3660:
            raise ValidationError("Select up to ten years in chronological order.")
        domain = [
            ("company_id", "=", cid),
            ("production_id", "!=", False),
            "|",
            ("effective", "=", True),
            ("review_state", "!=", "approved"),
        ]
        for key, model in (
            ("product", "product.product"),
            ("center", "mrp.workcenter"),
        ):
            value = filters.get(key)
            if value is not None and (
                type(value) != int
                or not self.env[model].search_count(
                    [("id", "=", value), ("company_id", "in", [False, cid])]
                )
            ):
                raise AccessError("Filter unavailable.")
        current = self.search(domain)
        current._guard_reporting()
        products = current.product_id
        if filters.get("product"):
            current = current.filtered(lambda r: r.product_id.id == filters["product"])
        approved = current.filtered("effective")
        work = current - approved
        pending = work.filtered(lambda r: r.review_state == "pending")
        issues = current.exception_ids.filtered_domain(OPEN)
        critical = issues.filtered(lambda e: e.severity == "critical")
        blocks = issues.filtered("blocking")
        chains = work.filtered(
            lambda r: (
                r.scope == "batch"
                or len(r.production_id.production_group_id.production_ids) > 1
            )
        )
        waiting = (
            chains.filtered(lambda r: r.production_key not in effective_keys)
            if (effective_keys := set(approved.mapped("production_key")))
            else chains
        )
        queues = [
            bucket("Pending reviews", pending),
            bucket("Critical", critical),
            bucket("Blocking", blocks),
            bucket("Open exceptions", issues),
            bucket("Awaiting consolidation", waiting),
            bucket("Source divergence", approved.filtered("stale")),
            bucket("Stale working", work.filtered("stale")),
            bucket("Working records", work),
        ]
        for q in ("verified", "estimated"):
            queues.append(
                bucket(
                    "Approved · " + q, approved.filtered(lambda r, q=q: r.quality == q)
                )
            )
        for q in ("incomplete", "unsupported", "provisional", "verified", "estimated"):
            queues.append(
                bucket("Working · " + q, work.filtered(lambda r, q=q: r.quality == q))
            )
        members = current.filtered(lambda r: r.scope == "batch").actual_order_ids
        for status in ("pending", "approved"):
            queues.append(
                bucket(
                    "Local MO · " + status,
                    members.filtered(
                        lambda line, status=status: line.member_state == status
                    ),
                )
            )
        for queue in queues:
            queue["queue"] = True
        dates = {
            r.id: fields.Datetime.context_timestamp(self, r.production_end).date()
            for r in approved
            if r.production_end
        }
        eligible = approved.filtered(
            lambda r: (
                r.reconciled
                and r.quality == quality
                and r.currency_id == company.currency_id
                and r.id in dates
                and start <= dates[r.id] <= end
                and (
                    r.scope == "batch"
                    and scope == "canonical"
                    or r.scope == "individual"
                    and len(r.production_id.production_group_id.production_ids) <= 1
                )
            )
        )
        block_ids = set(blocks.rollup_id.ids)
        critical_ids = set(critical.rollup_id.ids)
        attention = work.sorted(
            key=lambda r: (
                r.id not in block_ids,
                r.id not in critical_ids,
                r.review_state != "pending",
                not r.stale,
                -r.variance,
                r.id,
            )
        )
        preview = [
            bucket(
                r.name,
                r,
                product=r.product_id.display_name,
                state=r.review_state,
                quality=r.quality or "Not calculated",
                stale=r.stale,
                checked=r.checked_at,
                actual=r.known_cost if r.calculated_at else None,
                net=r.variance if r.reconciled else None,
            )
            for r in attention[:8]
        ]
        period = (
            "%Y-%m-%d"
            if (end - start).days < 40
            else "%Y-%m"
            if (end - start).days < 760
            else "%Y"
        )
        trend = [
            bucket(key, rows, **totals(rows))
            for key, rows in sorted(
                eligible.grouped(lambda r: dates[r.id].strftime(period)).items()
            )
        ]
        product_rows = []
        for product, rows in eligible.grouped("product_id").items():
            unit = rows[0].uom_id
            qty = (
                sum(
                    r.uom_id._compute_quantity(r.completed, unit, round=False)
                    for r in rows
                )
                if unit
                and all(
                    r.uom_id
                    and r.uom_id._has_common_reference(unit)
                    and r.output_factor == r.uom_id.factor
                    for r in rows
                )
                else None
            )
            values = totals(rows)
            product_rows.append(
                bucket(
                    product.display_name,
                    rows,
                    category=product.categ_id.display_name,
                    qty=qty,
                    unit=unit.name,
                    unitCost=ratio(values["actual"], qty),
                    unitPlan=ratio(values["plan"], qty),
                    **values,
                )
            )
        composition = [
            bucket(
                label, eligible, value=sum(sum(r[f] for f in names) for r in eligible)
            )
            for label, names in [
                ("Materials", ["actual_material"]),
                ("Machine", ["actual_machine"]),
                ("Labour", ["actual_labour"]),
                ("Overhead", ["actual_overhead", "actual_batch"]),
                ("Native", ["actual_native"]),
            ]
        ]
        lines = eligible.variance_ids
        drivers = []
        for (category, split), rows in lines.grouped(
            lambda l: (l.category, l.split)
        ).items():
            measures = [("", "difference")]
            if split:
                measures = [
                    (
                        {
                            "Machine": " time",
                            "Labour": " efficiency",
                            "Material": " usage",
                        }.get(category, " quantity"),
                        "base_delta",
                    ),
                    (" price" if category == "Material" else " rate", "rate_delta"),
                ]
            for suffix, key in measures:
                drivers.append(
                    bucket(category + suffix, rows, value=sum(rows.mapped(key)))
                )
        ops = lines.filtered(
            lambda l: l.operation_id or l.category == "Unplanned operation"
        )
        centers = ops.workcenter_id
        if filters.get("center"):
            ops = ops.filtered(lambda l: l.workcenter_id.id == filters["center"])

        def conversion(label, rows):
            plan = sum(rows.mapped("comparable"))
            cost = sum(rows.mapped("actual"))
            return bucket(
                label,
                rows,
                plan=plan,
                actual=cost,
                value=cost - plan,
                percent=ratio(100 * (cost - plan), plan),
            )

        operations = [
            conversion(label, rows)
            for label, rows in ops.grouped(
                lambda l: l.operation_id.operation_id.name or l.name
            ).items()
        ]
        center_rows = []
        for (center, mode), rows in ops.grouped(
            lambda l: (
                l.workcenter_id,
                l.operation_id.method if l.category != "Method change" else "changed",
            )
        ).items():
            row = conversion(
                (center.display_name or "Unknown") + " · " + (mode or "unplanned"), rows
            )
            row["count"] = len(rows.operation_id) + len(
                rows.filtered(lambda line: not line.operation_id)
            )
            for cat in ("Machine", "Labour"):
                detail = rows.filtered(lambda l, cat=cat: l.category == cat and l.split)
                row[cat] = (
                    [sum(detail.mapped(k)) for k in ("planned_qty", "actual_qty")]
                    if detail
                    else None
                )
            center_rows.append(row)

        def choices(records):
            return [[r.id, r.display_name] for r in records.sorted("display_name")]

        return {
            "company": cid,
            "companies": choices(self.env.companies),
            "currency": company.currency_id.id,
            "code": company.currency_id.name,
            "products": choices(products),
            "centers": choices(centers),
            "queues": queues,
            "preview": preview,
            "trend": trend,
            "productRows": product_rows,
            "centerRows": center_rows,
            "operations": sorted(operations, key=lambda r: -r["value"]),
            "drivers": drivers,
            "composition": composition,
            "allOps": bucket("Conversion analysis", ops),
            "allLines": bucket("Variance categories", lines),
            "positive": bucket(
                "Gross unfavorable", eligible.filtered(lambda r: r.variance > 0)
            ),
            "negative": bucket(
                "Gross favorable", eligible.filtered(lambda r: r.variance < 0)
            ),
            "financial": bucket("Effective approvals", eligible, **totals(eligible)),
        }


OPEN = [("status", "in", ["open", "assigned", "reopened"])]


class CostReport(models.AbstractModel):
    _name = "report.gt_mrp_operation_cost_rollup.cost_pdf"
    _description = "Manufacturing cost report"

    def _get_report_values(self, docids, data=None):
        if not docids or any(type(i) != int or i <= 0 for i in docids):
            raise AccessError("Invalid report selection.")
        docs = self.env[PREFIX + "rollup"].browse(docids)
        if docs.exists() != docs:
            raise AccessError("Report unavailable.")
        docs._guard_reporting()
        return {
            "docs": docs,
            "doc_ids": docids,
            "doc_model": docs._name,
            "variance": self._name.endswith(".variance_pdf"),
        }


class VarianceReport(models.AbstractModel):
    _name = "report.gt_mrp_operation_cost_rollup.variance_pdf"
    _inherit = "report.gt_mrp_operation_cost_rollup.cost_pdf"
    _description = "Manufacturing variance report"
