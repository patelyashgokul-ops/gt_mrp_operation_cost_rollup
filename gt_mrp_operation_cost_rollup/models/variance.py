"""Compare a Phase 2 calculation to confirmation evidence without reading live prices."""

from collections import defaultdict
from math import fsum, isclose

from .cost_source import digest


def percent(delta, base):
    return f"{delta * 100 / base:.6f}%" if base else "N/A"


def hits(policy, delta, base, center=None):
    limits = policy["limits"]
    if center is not None:
        limits = {
            "operation": policy["overrides"].get(str(center), limits.get("operation"))
        }
    result = {}
    for key in ("operation",) if center is not None else ("absolute", "percent"):
        pair = limits.get(key)
        value = delta if key != "percent" else delta * 100 / base if base else None
        if pair and value is not None and value > 0 and value >= pair[0]:
            result[key] = {
                "value": value,
                "warning": pair[0],
                "critical": pair[1],
                "level": "critical" if value >= pair[1] else "warning",
            }
    return result


class Comparison:
    def __init__(self, roll, engine, values, policy):
        self.r, self.v, self.policy = roll, values, policy
        self.money = engine.money
        self.rows = defaultdict(list)
        for row in engine.rows:
            self.rows[row["component"]].append(row)
        self.lines = []
        self.issues = {}
        self.result = {
            "comparable": 0,
            "volume_effect": 0,
            "variance": 0,
            "unit_variance": 0,
            "comparable_unit": 0,
            "percentage": "N/A",
            "reconciled": False,
            "assessment": policy,
            "scope": "batch" if len(engine.chain) > 1 else "individual",
        }
        self.ratio = values["completed"] / roll.quantity if roll.quantity else 0

    def flag(
        self,
        category,
        name,
        blocking=True,
        expected=0,
        actual=0,
        details=None,
        severity=None,
    ):
        data = {
            "category": category,
            "name": name,
            "description": name,
            "blocking": blocking,
            "amount": expected,
            "actual": actual,
            "difference": actual - expected,
            "evidence": details or {},
            "severity": severity or ("critical" if blocking else "warning"),
        }
        key = digest(data)
        self.issues[key] = dict(data, fingerprint=key)

    def limit(self, base, actual, center=None, label="Manufacturing"):
        triggers = hits(self.policy, self.money(actual - base), base, center)
        if triggers:
            level = (
                "critical"
                if any(t["level"] == "critical" for t in triggers.values())
                else "warning"
            )
            self.flag(
                "Operation overrun" if center else "Manufacturing overrun",
                label + " overrun",
                False,
                base,
                actual,
                triggers,
                level,
            )

    def add(
        self,
        category,
        original,
        base,
        actual,
        rows,
        op=None,
        mat=None,
        split=None,
        note="",
    ):
        delta = actual - base
        sources = [r["identity"] for r in rows]
        label = (
            ", ".join(sources) or f"Plan #{(op or mat).id}"
            if op or mat or rows
            else "Original batch"
        )
        first = rows[0] if rows else {}
        data = {
            "name": label,
            "category": category,
            "amount": original,
            "comparable": base,
            "actual": actual,
            "difference": delta,
            "percentage": percent(delta, base),
            "operation_id": op.id if op else False,
            "material_id": mat.id if mat else False,
            "workcenter_id": first.get("workcenter_id")
            or (op.workcenter_id.id if op else False),
            "product_id": first.get("product_id")
            or (mat.product_id.id if mat else False),
            "sources": sources,
            "classification": "Estimated"
            if any(
                (x["component"] == "material" and x.get("estimated"))
                or x.get("payload", {}).get("estimate_method") == "native"
                or (
                    x.get("payload", {}).get("estimate_method") == "crew"
                    and (
                        category in ("Labour", "Method change", "Unplanned operation")
                        or (
                            category == "Variable overhead"
                            and x["payload"]["basis"] == "labour"
                        )
                    )
                )
                for x in rows
            )
            else "Verified",
            "explanation": note or f"{category} · {actual:g} less {base:g}",
        }
        if split:
            planned, qty, rate = split
            if qty or not actual:
                usage = (qty - planned) * rate
                price = actual - qty * rate
                data.update(
                    split=True,
                    planned_qty=planned,
                    actual_qty=qty,
                    planned_rate=rate,
                    actual_rate=actual / qty if qty else 0,
                    base_delta=usage,
                    rate_delta=price,
                    explanation=f"{category} · ({qty:g} − {planned:g}) × {rate:g} = {usage:g}. Applied cost less {qty:g} × {rate:g} = {price:g}. "
                    + note,
                )
            else:
                data["explanation"] += " · Net zero quantity, rate unavailable"
        self.lines.append(dict(data, fingerprint=digest(data)))

    def materials(self):
        r = self.r
        evidence = {
            s.source_key: s.payload for s in r.source_ids if s.component == "material"
        }
        groups = defaultdict(list)
        for row in self.rows["material"]:
            groups[row["product_id"]].append(row)
        for product, plans in r.material_ids.grouped("product_id").items():
            if not product:
                self.flag("Material identity", "Missing original product")
                continue
            rows = groups.pop(product.id, [])
            # An exact original move with a changed product is direct replacement evidence.
            if not rows and len(plans) == 1 and plans.move_id:
                replacement = [
                    x
                    for rr in groups.values()
                    for x in rr
                    if x["payload"]["original_move"] == plans.move_id.id
                ]
                if (
                    replacement
                    and replacement[0]["product_id"]
                    not in r.material_ids.product_id.ids
                ):
                    for x in replacement:
                        groups[x["product_id"]].remove(x)
                    self.add(
                        "Substitution",
                        plans.amount,
                        plans.amount * self.ratio,
                        sum(x["amount"] for x in replacement),
                        replacement,
                        mat=plans,
                        note=f"Same demand move #{plans.move_id.id}, product #{product.id} replaced by #{replacement[0]['product_id']}. Compare extended costs in respective units.",
                    )
                    continue
            total = sum(plans.mapped("amount"))
            qty = 0
            for p in plans:
                frozen = evidence.get(p.move_id.id, {})
                if frozen.get("base_id") == product.uom_id.id:
                    qty += frozen["normalized"]
                elif p.uom_id == product.uom_id and not frozen.get("base_id"):
                    qty += p.quantity
                else:
                    self.flag(
                        "Material units",
                        "Missing frozen conversion for material #" + str(p.id),
                    )
            actual = sum(x["amount"] for x in rows)
            consumed = sum(x["quantity"] for x in rows)
            self.add(
                "Material" if rows else "Unused material",
                total,
                total * self.ratio,
                actual,
                rows,
                mat=plans[0],
                split=(qty * self.ratio, consumed, total / qty)
                if qty and rows
                else None,
                note=f"Planned lines {plans.ids}, normalized unit #{product.uom_id.id}",
            )
        for rows in groups.values():
            if rows:
                actual = sum(x["amount"] for x in rows)
                self.add("Unplanned material", 0, 0, actual, rows)
                self.flag(
                    "Unplanned material", self.lines[-1]["name"], False, 0, actual
                )

    def operations(self):
        r = self.r
        plans = r.operation_ids
        matched = defaultdict(list)
        by_routing = plans.grouped(lambda p: p.operation_id.id)
        for x in self.rows["operation"]:
            key = x["payload"]["operation"]
            candidates = by_routing.get(key, plans.browse()) if key else plans.browse()
            plan = plans.browse(x["plan_id"]) if x["plan_id"] else candidates
            if x["payload"]["state"] != "done":
                self.flag("Operation incomplete", x["identity"])
            if len(plan) > 1 or (plan and plan.operation_id.id != key):
                self.flag("Ambiguous operation", x["identity"])
            elif plan:
                matched[plan.id].append(x)
            else:
                self.add("Unplanned operation", 0, 0, x["conversion"], [x])
                self.flag(
                    "Unplanned operation", x["identity"], False, 0, x["conversion"]
                )
                self.limit(0, x["conversion"], x["workcenter_id"], x["identity"])
        for p in plans:
            rows = matched[p.id]
            centers = {x["workcenter_id"] for x in rows}
            if len(centers) > 1 or len({x["production_id"] for x in rows}) != len(rows):
                self.flag(
                    "Ambiguous operation", f"Repeated or mixed centers on plan #{p.id}"
                )
                continue
            if not isclose(self.ratio, 1) and (
                not isclose(p.setup_minutes + p.execution_minutes, p.minutes)
                or min(p.setup_minutes, p.execution_minutes) < 0
            ):
                self.flag(
                    "Missing setup split",
                    f"Plan #{p.id} lacks frozen setup and execution",
                )
                continue
            hours = (
                (p.setup_minutes + p.execution_minutes * self.ratio) / 60
                if not isclose(self.ratio, 1)
                else p.minutes / 60
            )
            factor = hours / (p.minutes / 60)
            base = (p.amount - p.fixed) * factor + p.fixed
            actual = sum(x["conversion"] for x in rows)
            center = next(iter(centers), p.workcenter_id.id)
            label = f"Plan #{p.id}"
            self.limit(base, actual, center, label)
            if not rows:
                self.add("Removed operation", p.amount, base, 0, [], op=p)
                self.flag("Removed operation", label, False, base, 0)
                continue
            if center != p.workcenter_id.id or any(
                x["payload"]["sequence"] != p.sequence for x in rows
            ):
                self.flag(
                    "Center or sequence changed",
                    label,
                    False,
                    base,
                    actual,
                    {
                        "center": center,
                        "sequences": [x["payload"]["sequence"] for x in rows],
                    },
                )
            if any(x["origin"] != p.method for x in rows):
                self.add("Method change", p.amount, base, actual, rows, p)
                self.flag("Method change", label, False, base, actual)
                continue
            if p.method == "native":
                self.add("Native", p.amount, base, actual, rows, p)
                continue

            def summed(k, rows=rows):
                return sum(x[k] for x in rows)

            people = hours * p.operators
            machine = summed("machine_hours")
            labour = summed("person_hours")
            self.add(
                "Machine",
                p.machine_cost,
                hours * p.machine,
                summed("machine_cost"),
                rows,
                p,
                split=(hours, machine, p.machine),
            )
            self.add(
                "Labour",
                p.labour_cost,
                people * p.labour,
                summed("labour_cost"),
                rows,
                p,
                split=(people, labour, p.labour),
                note="See crew method and supplemental entries in sources.",
            )
            fixed = sum(self.money(x["payload"]["fixed"]) for x in rows)
            self.add("Fixed overhead", p.fixed, p.fixed, fixed, rows, p)
            planned, used = (
                (hours, machine) if p.basis == "machine" else (people, labour)
            )
            self.add(
                "Variable overhead",
                p.overhead_cost - p.fixed,
                planned * p.overhead,
                summed("overhead_cost") - fixed,
                rows,
                p,
                split=(planned, used, p.overhead)
                if all(x["payload"]["basis"] == p.basis for x in rows)
                else None,
                note=p.basis + " hours planned",
            )

    def run(self):
        r, v = self.r, self.v
        if (
            not r.complete
            or not r.uom_id
            or (r.output_factor and r.output_factor != r.uom_id.factor)
        ):
            self.flag(
                "Baseline", "Incomplete original estimate or changed output units"
            )
        for rows in self.rows.values():
            for x in rows:
                if x.get("issue"):
                    for issue in x["issue"].split(" / "):
                        self.flag(issue, x["identity"] + " · " + issue)
                if x.get("estimated") and x["component"] in ("material", "operation"):
                    kind = (
                        "reference"
                        if x["component"] == "material"
                        else x["payload"].get("estimate_method")
                    )
                    if kind:
                        self.flag(
                            "Estimated " + kind,
                            x["identity"] + " · " + x["notes"],
                            kind not in self.policy["permitted"],
                            0,
                            x.get("amount", x.get("conversion")),
                            {"method": kind},
                        )
        if not v["has_unit"] or v["wip"] or self.ratio <= 0:
            self.flag("Scope", "Completed output or source attribution unresolved")
            return self
        if not r.complete or not r.uom_id:
            return self
        self.materials()
        self.operations()
        self.add(
            "Batch overhead",
            r.planned_batch,
            r.planned_batch,
            v["actual_batch"],
            [x for x in self.rows["overhead"] if x["basis"] == "batch"],
        )
        if any(
            x["blocking"] and not x["category"].startswith("Estimated ")
            for x in self.issues.values()
        ):
            self.lines.clear()
            return self
        base = fsum(x["comparable"] for x in self.lines)
        actual = v["known_cost"]
        delta = actual - base
        if any(
            not r.currency_id.is_zero(fsum(x[k] for x in self.lines) - target)
            for k, target in [
                ("amount", r.amount),
                ("actual", actual),
                ("difference", delta),
            ]
        ) or not r.currency_id.is_zero(
            actual - v["verified_cost"] - v["estimated_cost"]
        ):
            self.flag("Reconciliation", "Financial reconciliation failed")
            return self
        self.result.update(
            comparable=base,
            volume_effect=base - r.amount,
            variance=delta,
            percentage=percent(delta, base),
            comparable_unit=base / v["completed"],
            unit_variance=delta / v["completed"],
            reconciled=True,
        )
        self.limit(base, actual)
        return self
