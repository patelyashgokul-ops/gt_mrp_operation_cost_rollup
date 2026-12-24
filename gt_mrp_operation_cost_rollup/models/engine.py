"""Build a single chain snapshot in memory. No writes to operational records."""

from collections import defaultdict
from datetime import timedelta
from math import isfinite

from odoo import fields
from odoo.exceptions import ValidationError


class Calculation:
    def __init__(self, roll, chain):
        self.roll, self.chain = roll, chain
        env = roll.env
        self.now = fields.Datetime.now()
        self.money = roll.currency_id.round
        self.policy = env["gt.mrp.cost.policy"].search(
            [("rollup_id", "=", (roll.parent_id or roll).id)], limit=1
        )
        # One2many reads can silently omit rows hidden by record rules.
        for records in (
            chain.sudo().workorder_ids,
            chain.sudo().workorder_ids.time_ids,
            chain.sudo().all_move_raw_ids,
            chain.sudo().all_move_ids,
            (chain.sudo().all_move_raw_ids | chain.sudo().all_move_ids).returned_move_ids,
        ):
            records.with_env(env).check_access("read")
        self.rows = []
        self.problems = []
        self.unsupported = False
        self.used = set()
        self.windows = defaultdict(list)
        self.crew = (
            env["gt.mrp.cost.labour.entry"]
            .search(
                [("production_id", "in", chain.ids), ("voided", "=", False)], order="id"
            )
            .grouped("workorder_id")
        )
        centers = chain.workorder_ids.workcenter_id
        self.profiles = {
            p.workcenter_id.id: p
            for p in env["gt.mrp.cost.profile"].search(
                [
                    ("company_id", "=", roll.company_id.id),
                    ("workcenter_id", "in", centers.ids),
                ]
            )
        }
        self.plan = {p.workorder_id.id: p for p in roll.operation_ids}
        self.materials = {m.move_id.id: m for m in roll.material_ids}
        self.direct = defaultdict(float)
        self.material_gaps = set()
        self.material_estimates = set()
        self.posted = set()
        self.verified = 0
        self.estimated = 0
        self.running = 0

    def line(self, kind, record, basis="source", **values):
        key = (kind, record._name, record.id, basis)
        if key in self.used:
            raise ValidationError(f"Duplicate cost source {key}")
        self.used.add(key)
        if (
            "company_id" in record._fields
            and record.company_id
            and record.company_id != self.roll.company_id
        ):
            raise ValidationError("Source outside costing company.")
        row = dict(
            component=kind,
            model_name=record._name,
            source_key=record.id,
            source_date=record.write_date,
            identity=f"{record._name} #{record.id}",
            production_id=self.mo.id,
            basis=basis,
            **values,
        )
        self.rows.append(row)
        return row

    def gap(self, row, message, unsupported=False):
        row["issue"] = " / ".join(filter(None, [row.get("issue"), message]))
        self.problems.append(f"{row['identity']} · {message}")
        self.unsupported |= unsupported

    def times(self, wo, row):
        end = None
        hours = 0
        spans = []
        for t in wo.time_ids.sorted(lambda t: (t.date_start or self.now, t.id)):
            start, stop = t.date_start, t.date_end or self.now
            eligible = t.loss_type == "productive" or (
                t.loss_type == "performance"
                and (not self.policy or self.policy.performance)
            )
            evidence = self.line(
                "time",
                t,
                workorder_id=wo.id,
                workcenter_id=t.workcenter_id.id,
                origin=t.loss_type,
                notes="Eligible elapsed time" if eligible else "Excluded category",
                unit="minutes",
                payload={
                    "start": start,
                    "end": t.date_end,
                    "loss": t.loss_id.id,
                    "user": t.user_id.id,
                },
            )
            if stop > self.now:
                self.gap(row, "Future productivity interval")
                row["blocked"] = True
                evidence["issue"] = "Future interval excluded"
                continue
            if not start or stop < start or t.workcenter_id != wo.workcenter_id:
                self.gap(row, "Invalid timer or work center", True)
                continue
            if not t.date_end:
                self.gap(row, "Open interval through calculation time")
                evidence["issue"] = "Open"
            evidence["quantity"] = (stop - start).total_seconds() / 60
            if not eligible:
                continue
            spans.append((start, stop))
            unique = max(0, (stop - max(start, end or start)).total_seconds()) / 3600
            evidence["machine_hours"] = unique
            end = max(stop, end or stop)
            hours += unique
            key = wo.workcenter_id.id
            for left, right, owner in self.windows[key]:
                if owner != wo.id and start < right and stop > left:
                    self.gap(row, "Overlapping work orders or copied time", True)
                    row["blocked"] = True
                    break
            self.windows[key].append((start, stop, wo.id))
        if not spans:
            self.gap(row, "Missing eligible time")
        if self.policy.multiple:
            self.gap(row, "Machine identity unresolved", True)
        if wo.qty_reported_from_previous_wo:
            self.gap(row, "Carried quantity requires time review")
        return hours, spans

    def operation(self, wo):
        plan = self.plan.get(wo.id)
        profile = self.profiles.get(wo.workcenter_id.id)
        row = self.line(
            "operation",
            wo,
            workorder_id=wo.id,
            workcenter_id=wo.workcenter_id.id,
            plan_id=plan.id if plan else False,
            planned=plan.minutes if plan else wo.duration_expected,
            origin=profile.method if profile else "Missing profile",
            unit="min",
            payload={
                "sequence": wo.sequence,
                "operation": wo.operation_id.id,
                "mode": wo.cost_mode,
                "state": wo.state,
                "profile": profile.id if profile else False,
                "reported": wo.qty_reported_from_previous_wo,
            },
        )
        hours, spans = self.times(wo, row)
        blocked = row.pop("blocked", False)
        entries = self.crew.get(wo, [])
        people = sum(r.hours for r in entries)
        for entry in entries:
            self.line(
                "labour",
                entry,
                workorder_id=wo.id,
                quantity=entry.hours,
                unit="person-hours",
                origin="Supplemental",
                payload={
                    "start": entry.start,
                    "finish": entry.finish,
                    "operator": entry.operator,
                    "evidence": entry.evidence,
                    "actor": entry.create_uid.id,
                },
            )
        native = wo._compute_current_operation_cost()
        row.update(
            machine_hours=hours,
            minutes=hours * 60,
            person_hours=people,
            native_cost=self.money(native),
            quantity=wo.get_duration(),
            rate=wo.costs_hour or wo.workcenter_id.costs_hour,
            notes="Native minutes and hourly rate for comparison",
        )
        estimated_before = self.estimated
        conversion = 0
        if not profile or wo.workcenter_id.company_id != self.roll.company_id:
            self.gap(row, "Missing company profile")
        elif blocked:
            row["notes"] = "Unresolved timer evidence excluded from conversion"
        elif profile.method == "native":
            if not wo.time_ids or row["rate"] <= 0:
                self.gap(row, "Missing native time or hourly cost")
            else:
                conversion = row["native_cost"]
                if not wo.costs_hour:
                    row["estimated"] = True
                    row["payload"]["estimate_method"] = "native"
                    self.estimated += conversion
                if row["quantity"] > hours * 60 + 0.01:
                    self.gap(row, "Native duration includes additional loss time")
        else:
            spans.extend((e.start, e.finish) for e in entries)
            day = min(spans)[0].date() if spans else None
            rate = profile._rate_at(day) if day else None
            if not rate:
                self.gap(row, "Missing actual date or approved rate")
            else:
                row.update(rate_id=rate.id, rate_date=day)
                row["payload"].update(
                    machine=rate.machine,
                    labour=rate.labour,
                    operators=rate.operators,
                    fixed=rate.fixed,
                    overhead=rate.overhead,
                    basis=rate.basis,
                    policy="First eligible UTC start",
                )
                if rate.end and any(
                    (b - timedelta(microseconds=1)).date() > rate.end for a, b in spans
                ):
                    self.gap(row, "Rate boundary requires allocation")
                missing = not entries and (
                    rate.labour or (rate.basis == "labour" and rate.overhead)
                )
                estimate = bool(missing and self.policy.crew and hours)
                if estimate:
                    row["payload"]["estimate_method"] = "crew"
                    people = hours * rate.operators
                    row.update(
                        person_hours=people,
                        estimated=True,
                        notes="Estimated crew times elapsed hours",
                    )
                elif missing:
                    self.gap(row, "Missing labour time")
                machine = self.money(hours * rate.machine)
                labour = self.money(people * rate.labour)
                overhead = 0
                for basis, qty, price in [
                    (
                        rate.basis,
                        hours if rate.basis == "machine" else people,
                        rate.overhead,
                    ),
                    ("fixed", 1, rate.fixed),
                ]:
                    charge = self.money(qty * price)
                    component = self.line(
                        "overhead",
                        wo,
                        basis,
                        workorder_id=wo.id,
                        origin="Operation",
                        quantity=qty,
                        rate=price,
                        rate_id=rate.id,
                        amount=charge,
                        estimated=estimate and basis == "labour",
                    )
                    if price and (
                        (basis == "labour" and missing and not estimate)
                        or (basis == "machine" and not hours and row.get("issue"))
                    ):
                        component["issue"] = "Unresolved hours"
                    overhead += charge
                    if component["estimated"]:
                        self.estimated += charge
                if estimate:
                    self.estimated += labour
                conversion = machine + labour + overhead
                row.update(
                    machine_cost=machine, labour_cost=labour, overhead_cost=overhead
                )
        direct = self.direct[wo.id]
        if not row.get("issue"):
            self.verified += conversion - (self.estimated - estimated_before)
        if wo.id in self.material_gaps:
            row["issue"] = " / ".join(
                filter(None, [row.get("issue"), "Unresolved direct material"])
            )
        if wo.id in self.material_estimates:
            row["estimated"] = True
        self.running += conversion + direct
        row.update(
            conversion=conversion,
            direct=direct,
            total=conversion + direct,
            cumulative=self.money(self.running),
        )
        return row

    @staticmethod
    def has_valuation(move):
        return "value" in move._fields and (move.is_in or move.is_out)

    def movement(self, move, base, raw, sign):
        if move.id in self.posted:
            raise ValidationError(
                "A stock movement has multiple manufacturing allocations."
            )
        self.posted.add(move.id)
        product = move.product_id
        if product.company_id and product.company_id != self.roll.company_id:
            raise ValidationError("Foreign product on movement.")
        unit = product.uom_id if raw else self.roll.uom_id
        qty = move.uom_id._compute_quantity(move.quantity, unit, round=False) * sign
        row = self.line(
            "material" if raw else "output",
            move,
            move_id=move.id,
            product_id=product.id,
            quantity=qty,
            unit=unit.name,
            origin="Done movement",
            payload={
                "date": move.date,
                "original_qty": move.quantity,
                "uom": move.uom_id.id,
                "normalized": unit.id,
                "original_move": base.id,
                "sign": sign,
            },
        )
        if (
            product != base.product_id
            or move.is_scrap
            or qty * sign <= 0
            or (
                sign < 0
                and (
                    move.location_id != base.location_dest_id
                    or move.location_dest_id != base.location_id
                    or move.returned_move_ids
                )
            )
        ):
            self.gap(row, "Unsupported reversal or scrap disposition", True)
            return 0
        if not raw:
            if product != self.roll.product_id or base.byproduct_id:
                self.gap(row, "By-product allocation unsupported", True)
                return 0
            return qty
        plan = self.materials.get(base.id)
        if plan and plan.product_id != product:
            row["payload"]["substituted_product"] = plan.product_id.id
        row.update(planned=plan.quantity if plan else base.product_uom_qty)
        row["payload"].update(
            planned_unit_cost=plan.unit_cost if plan and not plan.issue else None,
            planned_uom=plan.uom_id.id if plan else base.uom_id.id,
        )
        wo = base.workorder_id
        if wo and wo.production_id != self.mo:
            self.gap(row, "Inconsistent operation allocation", True)
            wo = False
        if wo:
            row.update(workorder_id=wo.id)
        valued = self.has_valuation(move)
        if valued:
            if (
                move.is_out != (sign > 0)
                or move.is_in != (sign < 0)
                or move.value * sign > 0
                or move.company_currency_id != self.roll.currency_id
                or unit.compare(move._get_valued_qty(), abs(qty))
            ):
                self.gap(
                    row, "Ambiguous valuation direction, quantity or currency", True
                )
                if wo:
                    self.material_gaps.add(wo.id)
                return 0
            amount = self.money(-move.value)
            self.verified += amount
            row.update(
                origin="Historical move valuation",
                rate=amount / qty,
                notes="Negated signed move total once",
            )
        elif self.policy.reference and product.standard_price > 0:
            if wo:
                self.material_estimates.add(wo.id)
            amount = self.money(product.standard_price * qty)
            self.estimated += amount
            row.update(
                origin="Estimated current reference",
                rate=product.standard_price,
                estimated=True,
                notes="Company price at calculation time",
            )
        else:
            if wo:
                self.material_gaps.add(wo.id)
            row.update(origin="Missing")
            self.gap(row, "Missing material valuation")
            return 0
        row["amount"] = amount
        if wo:
            self.direct[wo.id] += amount
        return amount

    def movements(self, moves, raw):
        result = 0
        for base in moves.sorted("id"):
            if base.state != "done" or base.origin_returned_move_id:
                if base.state == "done" and base.origin_returned_move_id not in moves:
                    self.gap(self.summary, "Unmatched return", True)
                continue
            result += self.movement(base, base, raw, 1)
            returned = 0
            for move in base.returned_move_ids.sorted("id"):
                if move.state == "done":
                    returned += move.uom_id._compute_quantity(
                        move.quantity, base.uom_id, round=False
                    )
                    result += self.movement(move, base, raw, -1)
            if returned > base.quantity + 1e-8:
                self.gap(self.summary, "Excess reversal", True)
        return result

    def run(self):
        root = self.roll
        self.mo = self.chain[0]
        seq = self.chain.mapped("backorder_sequence")
        if seq != [0] and (len(seq) < 2 or seq != list(range(1, len(seq) + 1))):
            raise ValidationError(
                "Cannot reconcile incomplete or duplicate backorder sequences."
            )
        if root.currency_id != root.company_id.currency_id:
            raise ValidationError(
                "Original currency differs from manufacturing company."
            )
        fee = self.money(self.policy.batch_fee)
        self.verified += fee
        if self.policy:
            self.line(
                "policy",
                self.policy,
                origin="Manager instruction",
                payload={
                    "reference": self.policy.reference,
                    "crew": self.policy.crew,
                    "multiple": self.policy.multiple,
                    "performance": self.policy.performance,
                    "reason": self.policy.reason,
                },
            )
        if fee:
            self.line(
                "overhead",
                self.policy,
                "batch",
                origin="Original batch",
                quantity=1,
                rate=fee,
                amount=fee,
            )
        ops = []
        output = material = 0
        for mo in self.chain:
            self.mo = mo
            start = len(self.problems)
            order = self.summary = self.line(
                "order",
                mo,
                origin=mo.state,
                quantity=mo.product_qty,
                unit=mo.uom_id.name,
                payload={
                    "group": mo.production_group_id.id,
                    "uom": mo.uom_id.id,
                    "sequence": mo.backorder_sequence,
                },
            )
            if (
                mo.move_byproduct_ids
                or mo.bom_id.type == "subcontract"
                or mo.unbuild_ids.filtered(lambda u: u.state == "done")
            ):
                self.gap(
                    order, "Unsupported joint output, subcontract or unbuild", True
                )
            if mo.state == "cancel":
                self.gap(order, "Cancelled production")
            mat = self.movements(mo.all_move_raw_ids, True)
            qty = self.movements(mo.all_move_ids, False)
            if qty <= 0:
                self.gap(order, "No completed primary output")
            if (
                mo.state == "done"
                and mo.bom_id.bom_line_ids
                and not mo.move_raw_ids.filtered(lambda m: m.state == "done")
            ):
                self.gap(order, "No posted components")
            if mo.bom_id.operation_ids and not mo.workorder_ids:
                self.gap(order, "Missing work orders")
            rows = [
                self.operation(wo)
                for wo in mo.workorder_ids.sorted(lambda w: (w.sequence, w.id))
            ]
            if not rows and not mo.move_raw_ids:
                self.gap(order, "No cost sources")
            ops.extend(rows)
            conversion = sum(r["conversion"] for r in rows)
            batch = fee if mo == self.chain[0] else 0
            order.update(
                output=qty,
                material_cost=mat,
                conversion=conversion,
                batch_cost=batch,
                total=self.money(mat + conversion + batch),
                notes="Check source issues"
                if len(self.problems) > start
                else "Sources resolved",
            )
            material += mat
            output += qty
        wip = any(m.state != "done" for m in self.chain)
        if wip:
            self.gap(self.summary, "WIP allocation unresolved")
        total = self.money(material + fee + sum(r["conversion"] for r in ops))
        if not all(isfinite(v) for v in (total, output, self.estimated)):
            raise ValidationError("Invalid numeric source.")
        estimated = any(r.get("estimated") for r in self.rows)
        quality = (
            "unsupported"
            if self.unsupported
            else "provisional"
            if wip
            else "incomplete"
            if self.problems
            else "estimated"
            if estimated
            else "verified"
        )
        unit = not self.problems and output > 0
        return {
            "known_cost": total,
            "estimated_cost": self.money(self.estimated),
            "verified_cost": self.money(self.verified),
            "actual_material": self.money(material),
            "actual_batch": fee,
            "actual_conversion": self.money(sum(r["conversion"] for r in ops)),
            "actual_labour": self.money(sum(r.get("labour_cost", 0) for r in ops)),
            "actual_machine": self.money(sum(r.get("machine_cost", 0) for r in ops)),
            "actual_native": self.money(
                sum(r["conversion"] for r in ops if r["origin"] == "native")
            ),
            "actual_overhead": self.money(sum(r.get("overhead_cost", 0) for r in ops)),
            "planned_overhead": self.money(
                sum(root.operation_ids.mapped("overhead_cost"))
            ),
            "completed": output,
            "remaining": max(0, root.quantity - output),
            "has_unit": unit,
            "actual_unit": self.money(total / output) if unit else 0,
            "quality": quality,
            "warnings": "\n".join(self.problems),
            "unresolved": len(self.problems),
            "wip": wip,
            "has_estimates": estimated,
        }
