from datetime import timedelta
from math import isfinite

from odoo import fields, models
from odoo.exceptions import AccessError
from .cost_profile import ANALYST
from .cost_source import digest


def estimated_unit_cost(amount, quantity):
    return amount / quantity if quantity > 0 else None


class Production(models.Model):
    _inherit = "mrp.production"

    gt_cost_ids = fields.One2many(
        "gt.mrp.cost.rollup", "production_id", groups=ANALYST, readonly=True, copy=False
    )

    def action_open_gt_cost(self):
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group(ANALYST):
            raise AccessError("Cost analyst required.")
        roll = self.env["gt.mrp.cost.rollup"].search(
            [("production_id", "in", (self.production_group_id.production_ids or self).ids)],
            order="effective desc, revision desc",
            limit=1,
        )
        if not roll:
            return False
        return dict(
            type="ir.actions.act_window",
            res_model=roll._name,
            res_id=roll.id,
            views=[(False, "form")],
            name="Manufacturing cost rollup",
        )

    def action_confirm(self):
        drafts = self.filtered(
            lambda m: m.state == "draft" and not m.backorder_sequence
        )
        drafts.check_access("write")
        result = super().action_confirm()
        # Serialize competing confirmations on the MO before inserting the unique original.
        drafts.flush_recordset(["state"])
        for mo in drafts.filtered(
            lambda m: m.state in ("confirmed", "progress", "to_close")
        ):
            mo.sudo().with_context(
                {}, allowed_company_ids=[mo.company_id.id]
            )._capture_gt_cost()
        return result

    def _gt_operation(self, wo, stamp):
        center = wo.workcenter_id
        profile = self.env["gt.mrp.cost.profile"].search(
            [
                ("company_id", "=", self.company_id.id),
                ("workcenter_id", "=", center.id),
            ],
            limit=1,
        )
        start = wo.date_start or self.date_start or stamp
        minutes = wo.duration_expected
        _, setup, cleanup = center._get_capacity(
            wo.product_id, wo.uom_id, wo.production_bom_id.product_qty or 1
        )
        row = dict(
            setup_minutes=setup + cleanup,
            execution_minutes=max(0, minutes - setup - cleanup),
            workorder_id=wo.id,
            operation_id=wo.operation_id.id,
            sequence=wo.sequence,
            workcenter_id=center.id,
            method=profile.method,
            minutes=minutes,
            rate_date=start.date(),
        )
        if not profile or center.company_id != self.company_id:
            return dict(row, issue="Missing company work center profile")
        row.update(profile_id=profile.id, planned_start=start)
        if not isfinite(minutes) or minutes <= 0:
            return dict(row, issue="Missing expected duration")
        if profile.method == "native":
            price = wo.costs_hour or center.costs_hour
            if not isfinite(price) or price <= 0:
                return dict(row, issue="Unverified native hourly cost")
            return dict(row, native=price, amount=wo._compute_expected_operation_cost())
        rate = profile._rate_at(start.date())
        if not rate:
            return dict(row, issue="Missing approved rate")
        hours = minutes / 60
        people = hours * rate.operators
        overhead = rate.fixed + rate.overhead * (
            hours if rate.basis == "machine" else people
        )
        row.update(
            rate_id=rate.id,
            machine=rate.machine,
            labour=rate.labour,
            operators=rate.operators,
            fixed=rate.fixed,
            overhead=rate.overhead,
            basis=rate.basis,
            machine_hours=hours,
            person_hours=people,
            machine_cost=hours * rate.machine,
            labour_cost=people * rate.labour,
            overhead_cost=overhead,
            amount=hours * rate.machine + people * rate.labour + overhead,
        )
        finish = wo.date_finished or start + timedelta(minutes=minutes)
        row.update(planned_finish=finish)
        if rate.end and (finish - timedelta(microseconds=1)).date() > rate.end:
            row.update(issue="Operation spans rate boundary")
        return row

    def _capture_gt_cost(self):
        self.ensure_one()
        ledger = self.env["gt.mrp.cost.rollup"]
        if ledger.search_count(
            [("production_key", "=", self.id), ("kind", "=", "original")]
        ):
            return
        stamp = fields.Datetime.now()
        sources, materials, operations, issues = [], [], [], []
        evidence = self.env["gt.mrp.cost.source"]._evidence
        for move in self.move_raw_ids.filtered(lambda m: m.state != "cancel"):
            product = move.product_id
            qty = move.product_uom_qty
            if product.company_id and product.company_id != self.company_id:
                issues.append("Material outside manufacturing company")
                continue
            price = product.uom_id._compute_price(product.standard_price, move.uom_id)
            row = dict(
                move_id=move.id,
                product_id=product.id,
                quantity=qty,
                uom_id=move.uom_id.id,
                priced_at=stamp,
                origin="Company standard price",
            )
            if price > 0 and isfinite(price) and qty >= 0:
                row.update(unit_cost=price, amount=price * qty)
            else:
                row.update(issue="Unverified material cost or quantity")
            materials.append(row)
            material_data = dict(
                row,
                product_name=product.display_name,
                base_unit=product.uom_id.name,
                base_id=product.uom_id.id,
                normalized=move.uom_id._compute_quantity(
                    qty, product.uom_id, round=False
                ),
                product_write_date=product.write_date,
            )
            sources.append(
                evidence(
                    "material",
                    move,
                    material_data,
                    qty,
                    move.uom_id.name,
                    row.get("unit_cost"),
                    "Company standard price converted to demand UoM",
                )
            )
        for wo in self.workorder_ids.filtered(lambda w: w.state != "cancel"):
            row = self._gt_operation(wo, stamp)
            operations.append(row)
            operation_data = dict(
                row,
                duration_unit="minutes",
                cost_mode=wo.cost_mode,
                operation_name=wo.operation_id.name,
                center_name=wo.workcenter_id.name,
            )
            sources.append(
                evidence(
                    "operation",
                    wo,
                    operation_data,
                    row["minutes"],
                    "min",
                    row.get("native"),
                    f"{wo.workcenter_id.name} · mode {wo.cost_mode} · "
                    "Native hourly or detailed rates in evidence. One machine per detailed operation.",
                )
            )
            if wo.qty_reported_from_previous_wo:
                issues.append("Carried operation quantity")
        if not materials and not operations:
            issues.append("No planned cost sources")
        if not operations and self.bom_id.operation_ids:
            issues.append("No planned work orders for routed BoM")
        if not materials and self.bom_id.bom_line_ids:
            issues.append("No planned raw moves for component BoM")
        if self.move_byproduct_ids or self.bom_id.type == "subcontract":
            issues.append("Unsupported output allocation or subcontracting")
        if estimated_unit_cost(0, self.product_qty) is None:
            issues.append("Unit cost unavailable for nonpositive output")
        issues.extend(r["issue"] for r in operations + materials if r.get("issue"))
        values = dict(
            name=self.name,
            production_key=self.id,
            production_id=self.id,
            product_id=self.product_id.id,
            bom_id=self.bom_id.id,
            quantity=self.product_qty,
            uom_id=self.uom_id.id,
            captured=stamp,
            origin="MO confirmation",
            complete=not issues,
            issue="\n".join(dict.fromkeys(issues)),
            state="review" if issues else "calculated",
        )
        batch = self.company_id.gt_cost_threshold_ids.planned_batch or 0.0
        values.update(planned_batch=batch, output_factor=self.uom_id.factor)
        if not issues:
            mat = sum(r["amount"] for r in materials)
            ops = sum(r["amount"] for r in operations)
            values.update(
                materials=mat,
                operations=ops,
                amount=mat + ops + batch,
                unit_cost=estimated_unit_cost(mat + ops + batch, self.product_qty),
            )
        order_data = dict(
            values,
            product_name=self.product_id.display_name,
            production_group_id=self.production_group_id.id,
            backorder_sequence=self.backorder_sequence,
        )
        sources.append(
            evidence(
                "order",
                self,
                order_data,
                self.product_qty,
                self.uom_id.name,
                values.get("unit_cost"),
                "Original order quantities at confirmation",
            )
        )
        roll = ledger._freeze(dict(values, fingerprint=digest(sources)))
        for model, rows in [
            ("material", materials),
            ("operation", operations),
            ("source", sources),
        ]:
            for row in rows:
                self.env["gt.mrp.cost." + model]._freeze(dict(row, rollup_id=roll.id))
