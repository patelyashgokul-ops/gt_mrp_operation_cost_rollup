import logging
from datetime import timedelta
from time import perf_counter
from unittest.mock import patch

from odoo.exceptions import AccessError, ValidationError

from ..models.engine import Calculation
from ..models.variance import hits, percent
from . import test_actual as fixtures
from .common import CostCase

T = fixtures.T


class TestReview(CostCase):
    start = fixtures.TestActual.start
    policy = fixtures.TestActual.policy
    timer = fixtures.TestActual.timer
    person = fixtures.TestActual.person
    finish = fixtures.TestActual.finish

    def limits(self, **kw):
        return self.env["gt.mrp.cost.threshold"].with_user(self.manager).create(kw)

    def sample(self):
        self.profiles[1].active = False
        self.profiles.flush_recordset(["active"])
        profile = self.profiles.create(
            {"name": "Detail", "workcenter_id": self.centers[1].id, "method": "detail"}
        )
        self.rate(profile_id=profile.id, labour=0, fixed=0).action_approve()
        self.bom.operation_ids[1].time_cycle_manual = 120
        self.rate().action_approve()
        mo, r = self.start()
        self.finish(mo)
        for wo, mins in zip(mo.workorder_ids, [60, 180, 60]):
            self.timer(wo, minutes=mins)
        for person in ("a", "b"):
            self.person(wo, person)
        r.action_calculate_actual()
        return mo, r

    def decide(
        self, r, action="approve", reason="Reviewed signed evidence", issue=None
    ):
        wizard = (
            self.env["gt.mrp.cost.decision"]
            .with_user(self.manager)
            .create(
                {
                    "rollup_id": r.id,
                    "decision": action,
                    "reason": reason,
                    "exception_id": issue.id if issue else False,
                }
            )
        )
        return wizard.action_confirm()

    def test_a_d(self):
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional adapter absent")
        self.limits(percent=True, percent_warning=5, percent_critical=10)
        mo, r = self.sample()
        self.assertEqual(
            (r.amount, r.comparable, r.known_cost, r.variance, r.percentage),
            (840, 840, 900, 60, "7.142857%"),
            r.warnings,
        )
        self.assertAlmostEqual(r.unit_variance, 0.6)
        self.assertEqual(
            sum(
                r.variance_ids.filtered(lambda l: l.category == "Machine").mapped(
                    "base_delta"
                )
            ),
            60,
        )
        self.assertEqual(sum(r.variance_ids.mapped("rate_delta")), 0)
        issue = r.exception_ids
        self.assertEqual(issue.severity, "warning")
        r.action_calculate_actual()
        self.assertEqual(issue, r.exception_ids)
        start = perf_counter()
        r.action_submit()
        with self.assertRaises(ValidationError):
            self.decide(r)
        self.decide(r, "acknowledge", issue=issue)
        self.decide(r)
        logging.getLogger(__name__).info(
            "A submission, blocked attempt, acknowledgment and approval %.4fs",
            perf_counter() - start,
        )
        self.assertEqual(r.classification, "Approved Verified Actual")
        mo.move_raw_ids.value = -520
        r.action_check()
        self.assertTrue(r.stale)
        with self.assertRaises(ValidationError):
            self.decide(r, "revise", " ")
        result = self.decide(r, "revise")
        new = r.browse(result["res_id"])
        with self.assertRaises(ValidationError):
            self.decide(r, "revise")
        new.action_calculate_actual()
        self.assertEqual(
            (
                new.revision,
                new.amount,
                new.known_cost,
                new.variance,
                new.revision_delta,
            ),
            (2, 840, 920, 80, 20),
        )
        self.assertEqual(new.exception_ids.status, "open")
        new.action_submit()
        self.decide(new, "acknowledge", issue=new.exception_ids)
        self.decide(new)
        self.assertTrue(new.effective)
        self.assertFalse(r.effective)
        self.assertEqual((r.known_cost, r.amount), (900, 840))
        self.assertEqual(
            r.search([("effective", "=", True), ("production_key", "=", mo.id)]), new
        )

    def test_security(self):
        _mo, r = self.sample()
        with self.assertRaises(AccessError):
            r.with_user(self.operator).action_submit()
        with self.assertRaises(AccessError):
            r.action_approve()
        with self.assertRaises(AccessError):
            r.with_user(self.manager).with_context(
                allowed_company_ids=[self.other.id]
            ).action_approve()
        if not r.reconciled:
            self.skipTest("Optional adapter absent")
        r.action_submit()
        with self.assertRaises(ValidationError):
            self.decide(r, "reject", " ")
        self.decide(r, "reject")
        r.action_calculate_actual()
        r.action_submit()
        with (
            patch.object(
                type(r), "_event", side_effect=ValidationError("audit unavailable")
            ),
            self.assertRaises(ValidationError),
        ):
            self.decide(r)
        self.assertFalse(r.approved_by)
        self.assertEqual(r.review_state, "pending")
        self.decide(r)
        for children in (
            r,
            r.operation_ids,
            r.source_ids,
            r.material_ids,
            r.actual_ids,
            r.variance_ids,
            r.log_ids,
            r.exception_ids,
        ):
            obj = children.with_user(self.manager).with_context(
                import_file=True, approved=True
            )
            with self.assertRaises(AccessError):
                obj.write({"amount": 1})
            with self.assertRaises(AccessError):
                obj.unlink()
            with self.assertRaises(AccessError):
                obj.create({})
            with self.assertRaises(AccessError):
                obj.with_user(self.operator).search([])
        with self.assertRaises(AccessError):
            r.write({"review_state": "draft", "approved_by": False})
        with self.assertRaises(ValidationError):
            r.action_calculate_actual()

    def test_b(self):
        self.bom.operation_ids[:2].unlink()
        self.bom.operation_ids.time_cycle_manual = 120
        self.rate(end="2025-12-31", machine=70, labour=0, fixed=0).action_approve()
        self.rate(start="2026-01-01", labour=0, fixed=0).action_approve()
        mo, r = self.start(reference=True)
        self.raw.standard_price = 6
        mo.move_raw_ids.product_uom_qty = 110
        self.finish(mo)
        self.timer(mo.workorder_ids, minutes=180)
        r.action_calculate_actual()
        self.assertEqual(
            (r.comparable, r.known_cost, r.variance), (620, 870, 250), r.warnings
        )
        for name, a, b in [("Machine", 60, 30), ("Material", 50, 110)]:
            line = r.variance_ids.filtered(lambda x, name=name: x.category == name)
            self.assertEqual(
                (line.base_delta, line.rate_delta, line.difference), (a, b, a + b)
            )
        self.assertEqual(sum(r.variance_ids.mapped("difference")), 250)

    def test_f(self):
        self.bom.operation_ids[:2].unlink()
        self.bom.bom_line_ids.product_qty = 10
        self.rate().action_approve()
        mo, r = self.start(reference=True)
        self.finish(mo)
        self.timer(mo.workorder_ids)
        self.person(mo.workorder_ids, "a")
        self.person(mo.workorder_ids, "b")
        self.raw.standard_price = 6
        with patch.object(Calculation, "has_valuation", return_value=False):
            r.action_calculate_actual()
            r.action_submit()
            with self.assertRaises(ValidationError):
                self.decide(r)
            with self.assertRaises(ValidationError):
                self.decide(r, "acknowledge", issue=r.exception_ids)
            self.limits(allow_reference=True)
            r.action_check()
            self.assertTrue(r.stale)
            self.decide(r, "reject")
            r.action_calculate_actual()
            self.assertEqual(
                (r.verified_cost, r.estimated_cost, r.known_cost), (140, 60, 200)
            )
            r.action_submit()
            self.decide(
                r,
                "acknowledge",
                issue=r.exception_ids.filtered(lambda x: x.status == "open"),
            )
            self.decide(r)
            self.assertEqual(r.classification, "Approved Management Estimate")

    def test_chain(self):
        self.bom.operation_ids[1:].unlink()
        mo, r = self.start(reference=True, batch_fee=100)
        chain = mo._split_productions(amounts={mo: [60, 40]})
        for i, m in enumerate(chain):
            self.finish(m)
            self.timer(m.workorder_ids, T + timedelta(days=i), 180 if not i else 120)
            r.action_calculate_actual()
            if not i:
                self.assertFalse(r.reconciled)
                if not r.has_estimates:
                    order = r.actual_order_ids[0]
                    with self.assertRaises(ValidationError):
                        r.with_user(self.manager)._decide("local", "Premature", order)
                    order.action_submit_member()
                    with self.assertRaises(AccessError):
                        r._decide("local", "Unauthorized", order)
                    r.with_user(self.manager)._decide(
                        "reject_member", "Verify member", order
                    )
                    order.action_submit_member()
                    r.with_user(self.manager)._decide(
                        "local", "Signed local charges", order
                    )
                    self.assertEqual(order.member_state, "approved")
                    self.assertFalse(r.effective)
                    self.assertEqual(
                        r.log_ids.filtered(
                            lambda x: x.name == "Local MO approved"
                        ).evidence["total"],
                        640,
                    )
                with self.assertRaises(ValidationError):
                    r.action_submit()
        self.assertEqual(
            (r.scope, r.known_cost, r.variance),
            ("batch", 1000, 420),
            r.exception_ids.mapped("name"),
        )
        if not r.has_estimates:
            self.assertEqual(r.actual_order_ids[0].member_state, "approved")
            local = r.log_ids.filtered(lambda x: x.name == "Local MO approved")
            self.assertTrue(local.evidence["snapshot"])
            self.assertAlmostEqual(local.evidence["unit_cost"], 640 / 60)
            if "value" in mo.move_raw_ids._fields:
                old_value = mo.move_raw_ids.value
                mo.move_raw_ids.value = old_value - 5
                r.action_calculate_actual()
                self.assertEqual(r.actual_order_ids[0].member_state, "draft")
                self.assertEqual(local.evidence["total"], 640)
                mo.move_raw_ids.value = old_value
                r.action_calculate_actual()
                self.assertEqual(r.actual_order_ids[0].member_state, "draft")
            r.action_submit()
            self.decide(r)
            self.assertTrue(r.effective)

    def test_limits(self):
        policy = {
            "limits": {"absolute": [0, 100], "percent": [5, 10], "operation": [2, 10]},
            "overrides": {"7": [4, 20]},
        }
        self.assertEqual(percent(2, 0), "N/A")
        self.assertFalse(hits(policy, 0, 1))
        self.assertFalse(hits(policy, -1, 10))
        self.assertEqual(len(hits(policy, 5, 100)), 2)
        self.assertEqual(hits(policy, 100, 0)["absolute"]["level"], "critical")
        self.assertFalse(hits(policy, 3, 10, 7))
        self.assertTrue(hits(policy, 3, 10, 8))
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.limits(percent_warning=6, percent_critical=5)

    def test_c(self):
        self.limits(planned_batch=40)
        self.bom.operation_ids[:2].unlink()
        self.centers[-1].time_start = 60
        self.bom.operation_ids.time_cycle_manual = 120
        self.rate(machine=100, labour=0, fixed=0).action_approve()
        mo, r = self.start(reference=True, batch_fee=40)
        self.assertEqual(r.amount, 840)
        mo.qty_producing = 50
        mo.set_qty_producing()
        mo.move_raw_ids.picked = True
        mo.with_context(
            skip_backorder=True, skip_consumption=True, mo_ids_to_backorder=[]
        ).button_mark_done()
        self.assertEqual(mo.state, "done")
        mo.workorder_ids.time_ids.unlink()
        self.timer(mo.workorder_ids, minutes=138)
        r.action_calculate_actual()
        self.assertEqual(
            (r.completed, r.comparable, r.known_cost, r.variance, r.volume_effect),
            (50, 490, 520, 30, -350),
            r.warnings,
        )

    def test_labour_overhead(self):
        self.bom.operation_ids[:2].unlink()
        self.bom.operation_ids.time_cycle_manual = 120
        self.rate(end="2025-12-31", labour=22, overhead=12, fixed=30).action_approve()
        self.rate(start="2026-01-01", overhead=10).action_approve()
        mo, r = self.start(reference=True)
        self.finish(mo)
        self.timer(mo.workorder_ids, minutes=180)
        self.person(mo.workorder_ids, "first", minutes=180)
        self.person(mo.workorder_ids, "second", minutes=120)
        r.action_calculate_actual()
        for name, a, b in [("Labour", 20, 10), ("Variable overhead", 10, 6)]:
            line = r.variance_ids.filtered(lambda x, name=name: x.category == name)
            self.assertEqual(
                (line.base_delta, line.rate_delta, line.difference), (a, b, a + b)
            )
        self.assertEqual(
            r.variance_ids.filtered(
                lambda x: x.category == "Fixed overhead"
            ).difference,
            -10,
        )
        self.assertEqual(r.variance, 96)

    def test_e(self):
        self.rate().action_approve()
        mo, r = self.start()
        r.action_calculate_actual()
        self.assertFalse(r.reconciled)
        self.assertFalse(r.has_unit)
        with self.assertRaises(ValidationError):
            r.action_submit()
        self.finish(mo)
        for wo in mo.workorder_ids:
            self.timer(wo)
        if "value" not in mo.move_raw_ids._fields:
            self.skipTest("Optional adapter absent")
        mo.move_raw_ids.value = 500
        r.action_calculate_actual()
        self.assertIn("Ambiguous valuation", r.warnings)
        self.assertIn("Missing labour", r.warnings)
        with self.assertRaises(ValidationError):
            self.decide(r)
        self.assertFalse(r.approved_by)
        mo.move_raw_ids.value = -500
        self.person(wo, "a")
        self.person(wo, "b")
        r.action_calculate_actual()
        self.assertTrue(all(x.status == "resolved" for x in r.exception_ids))
        r.action_submit()
        mo.move_raw_ids.value = -501
        with self.assertRaises(ValidationError):
            self.decide(r)
        self.decide(r, "reject")
        r.action_calculate_actual()
        r.action_submit()
        self.decide(r)
        self.assertEqual(r.variance, 1)

    def test_reopen_attachment(self):
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional adapter absent")
        limit = self.limits(absolute=True, absolute_warning=60, absolute_critical=80)
        mo, r = self.sample()
        issue = r.exception_ids
        issue.with_user(self.manager).action_assign()
        self.decide(r, "acknowledge", issue=issue)
        r.action_calculate_actual()
        self.assertEqual(issue.status, "acknowledged")
        mo.move_raw_ids.value = -530
        r.action_calculate_actual()
        self.assertEqual(issue.status, "resolved")
        self.assertEqual(
            r.exception_ids.filtered(lambda e: e.status == "open").severity, "critical"
        )
        mo.move_raw_ids.value = -500
        r.action_calculate_actual()
        self.assertEqual(issue.status, "reopened")
        file = self.env["ir.attachment"].create(
            {
                "name": "Review evidence.txt",
                "raw": b"Private",
                "res_model": r._name,
                "res_id": r.id,
                "public": False,
            }
        )
        with self.assertRaises(AccessError):
            file.with_user(self.operator).read(["raw"])
        self.assertEqual(bytes(file.with_user(self.manager).raw), b"Private")
        limit.absolute = False
        r.action_check()
        self.assertTrue(r.stale)

    def test_estimated_crew(self):
        self.bom.operation_ids[:2].unlink()
        self.rate().action_approve()
        mo, r = self.start(reference=True, crew=True)
        self.finish(mo)
        self.timer(mo.workorder_ids, minutes=90)
        r.action_calculate_actual()
        line = r.variance_ids.filtered(lambda x: x.category == "Labour")
        self.assertEqual(
            (line.classification, line.base_delta, line.actual_qty),
            ("Estimated", 20, 3),
        )
        self.assertTrue(
            r.exception_ids.filtered(lambda e: e.category == "Estimated crew").blocking
        )

    def test_reconciliation_guard(self):
        self.bom.operation_ids.unlink()
        mo, r = self.start(reference=True)
        self.finish(mo)
        run = Calculation.run

        def wrong(engine):
            result = run(engine)
            result["known_cost"] += 1
            return result

        with patch.object(Calculation, "run", wrong):
            r.action_calculate_actual()
        self.assertFalse(r.reconciled)
        self.assertTrue(
            r.exception_ids.filtered(lambda e: e.category == "Reconciliation").blocking
        )
        with self.assertRaises(ValidationError):
            r.action_submit()
        r.action_calculate_actual()
        self.assertTrue(r.reconciled)
        self.assertEqual(r.variance, 0)

    def test_identity_changes(self):
        # Feed the comparison stage controlled changes to the Phase 2 source set.
        _mo, r = self.sample()
        if not r.has_unit:
            self.skipTest("Requires valuation")
        engine = Calculation(r, r._chain())
        values = engine.run()
        op = next(x for x in engine.rows if x["component"] == "operation")
        op["plan_id"] = False
        op["payload"]["operation"] = False
        mat = next(x for x in engine.rows if x["component"] == "material")
        mat["product_id"] = self.output.id
        mat["payload"]["original_move"] = -1
        c, _ = r._analyse(engine, values)
        diffs = {x["category"]: x["difference"] for x in c.lines}
        self.assertEqual(diffs["Unplanned operation"], 80)
        self.assertEqual(diffs["Removed operation"], -80)
        self.assertEqual(diffs["Unplanned material"], 500)
        self.assertEqual(diffs["Unused material"], -500)
        self.assertEqual(c.result["variance"], 60)
        op["plan_id"] = r.operation_ids[1].id
        c, _ = r._analyse(engine, values)
        self.assertFalse(c.result["reconciled"])
        self.assertIn("Ambiguous operation", [x["category"] for x in c.issues.values()])

    def test_missing_split(self):
        self.bom.operation_ids[1:].unlink()
        model = type(self.env["mrp.production"])
        original = model._gt_operation

        def old(record, wo, stamp):
            data = original(record, wo, stamp)
            data.pop("execution_minutes")
            data.pop("setup_minutes")
            return data

        with patch.object(model, "_gt_operation", old):
            mo, r = self.start(reference=True)
        self.finish(mo)
        self.timer(mo.workorder_ids)
        engine = Calculation(r, r._chain())
        values = engine.run()
        values["completed"] = 50
        c, _ = r._analyse(engine, values)
        self.assertFalse(c.result["reconciled"])
        self.assertIn("Missing setup split", [x["category"] for x in c.issues.values()])
        self.assertEqual(r.amount, 580)

    def test_rounding_uom(self):
        self.bom.operation_ids.unlink()
        dozen = self.env["uom.uom"].create(
            {
                "name": "Dozen sheets",
                "relative_uom_id": self.raw.uom_id.id,
                "relative_factor": 12,
            }
        )
        mo, r = self.start(reference=True)
        mo.move_raw_ids.write({"uom_id": dozen.id, "product_uom_qty": 10})
        self.finish(mo)
        if "value" in mo.move_raw_ids._fields:
            mo.move_raw_ids.value = -600.01
        r.action_calculate_actual()
        line = r.variance_ids.filtered(lambda l: l.category == "Material")
        self.assertEqual(line.actual_qty, 120)
        self.assertEqual(line.base_delta, 100)
        self.assertAlmostEqual(
            line.rate_delta, 0.01 if "value" in mo.move_raw_ids._fields else 0
        )
        self.assertTrue(r.reconciled)

    def test_company_policy(self):
        own = self.limits(absolute=True, absolute_warning=10, absolute_critical=15)
        self.manager.sudo().write({"company_ids": [(4, self.other.id)]})
        remote = (
            self.env["gt.mrp.cost.threshold"]
            .with_user(self.manager)
            .with_company(self.other)
            .create(
                {
                    "company_id": self.other.id,
                    "absolute": True,
                    "absolute_warning": 20,
                    "absolute_critical": 25,
                }
            )
        )
        self.assertTrue(hits(own._snapshot({}), 16, 100))
        self.assertFalse(hits(remote._snapshot({}), 16, 100))
        with self.assertRaises(AccessError):
            remote.with_user(self.manager).with_context(
                allowed_company_ids=[self.env.company.id]
            ).read(["absolute_warning"])
        with self.assertRaises(AccessError):
            own.with_user(self.analyst).write({"allow_reference": True})
        self.profiles[0].write(
            {"override_operation": True, "warning_limit": 12, "critical_limit": 16}
        )
        center = self.centers[0].id
        self.assertTrue(
            hits(own._snapshot({center: self.profiles[0]}), 12, 100, center)
        )

    def test_direct_fallback(self):
        self.bom.operation_ids[1:].unlink()
        self.bom.bom_line_ids.operation_id = self.bom.operation_ids
        self.limits(allow_reference=True)
        mo, r = self.start(reference=True)
        self.finish(mo)
        self.timer(mo.workorder_ids)
        with patch.object(Calculation, "has_valuation", return_value=False):
            r.action_calculate_actual()
            self.assertEqual(
                r.exception_ids.mapped("category"), ["Estimated reference"]
            )
            self.assertEqual(
                r.variance_ids.filtered(
                    lambda x: x.category == "Native"
                ).classification,
                "Verified",
            )
            self.assertEqual((r.verified_cost, r.estimated_cost), (80, 500))
            self.decide(r, "acknowledge", issue=r.exception_ids)
            r.action_submit()
            self.decide(r)
            self.assertEqual(r.classification, "Approved Management Estimate")

    def test_approval_preserves_manufacturing(self):
        """T180–184 across submission, rejection, approval and revision."""
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Requires the optional stock_account adapter")
        mo, roll = self.sample()

        def operational_state():
            self.env.flush_all()
            moves = mo.all_move_raw_ids | mo.all_move_ids
            return (
                mo.read(["state", "product_qty", "qty_producing", "write_date"]),
                mo.workorder_ids.read(["state", "write_date"]),
                moves.sorted("id").read(
                    ["quantity", "state", "picked", "value", "write_date"]
                ),
                (self.raw | self.output).sorted("id").read(["standard_price"]),
                self.env["stock.move"].search_count([]),
                self.env["account.move"].search_count([]),
            )

        before = operational_state()
        roll.action_submit()
        self.decide(roll, "reject", "Confirm source values")
        roll.action_calculate_actual()
        roll.action_submit()
        self.decide(roll)
        self.assertEqual(operational_state(), before)
        revision = roll.browse(
            self.decide(roll, "revise", "Independent recheck")["res_id"]
        )
        revision.action_calculate_actual()
        revision.action_submit()
        self.decide(revision)
        self.assertEqual(operational_state(), before)
        self.assertEqual(
            (roll.amount, roll.known_cost, revision.known_cost), (840, 900, 900)
        )
        self.assertTrue(revision.effective)
        self.assertFalse(roll.effective)
