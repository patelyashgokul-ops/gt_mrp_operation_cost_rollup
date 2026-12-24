import logging
from datetime import datetime, timedelta
from time import perf_counter
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError, ValidationError

from ..models.engine import Calculation
from .common import CostCase

T = datetime(2025, 3, 1, 9)
log = logging.getLogger(__name__)


class TestActual(CostCase):
    def start(self, **policy):
        mo = self.order()
        mo.action_confirm()
        roll = self.roll(mo)
        if policy:
            self.policy(roll, **policy)
        return mo, roll

    def policy(self, roll, **vals):
        return (
            self.env["gt.mrp.cost.policy"]
            .with_user(self.manager)
            .create({"rollup_id": roll.id, "reason": "Instruction", **vals})
        )

    def timer(self, wo, start=T, minutes=60):
        return self.env["mrp.workcenter.productivity"].create(
            wo._prepare_timeline_vals(
                1,
                start,
                start + timedelta(minutes=minutes) if minutes != None else False,
            )
        )

    def person(self, wo, name, start=T, minutes=60):
        return (
            self.env["gt.mrp.cost.labour.entry"]
            .with_user(self.analyst)
            .create(
                {
                    "workorder_id": wo.id,
                    "operator": name,
                    "start": start,
                    "finish": start + timedelta(minutes=minutes),
                    "evidence": "Signed timesheet",
                }
            )
        )

    def finish(self, mo):
        mo.qty_producing = mo.product_qty
        mo.set_qty_producing()
        mo.move_raw_ids.picked = True
        mo.with_context(skip_backorder=True, skip_consumption=True).button_mark_done()
        self.assertEqual(mo.state, "done")
        mo.workorder_ids.time_ids.unlink()

    def test_overrun(self):
        self.centers[1].costs_hour = 60
        self.bom.operation_ids[1].time_cycle_manual = 120
        self.rate().action_approve()
        mo, r = self.start(reference=True)
        self.assertEqual((r.amount, r.unit_cost), (840, 8.4))
        self.finish(mo)
        for wo, mins in zip(mo.workorder_ids, [60, 180, 60]):
            self.timer(wo, minutes=mins)
        self.person(wo, "a")
        self.person(wo, "b")
        moves = mo.move_raw_ids | mo.move_finished_ids

        def state():
            return (
                moves.read(
                    ["quantity", "state", "picked"]
                    + (["value"] if "value" in moves._fields else [])
                ),
                self.raw.standard_price,
                self.env["account.move"].search_count([])
                if "account.move" in self.env
                else None,
            )

        before = state()
        start = perf_counter()
        r.action_calculate_actual()
        elapsed = perf_counter() - start
        log.info(
            "A %.4fs %s sources %s %s",
            elapsed,
            len(r.actual_ids),
            r.known_cost,
            r.warnings,
        )
        self.assertEqual(state(), before)
        self.assertEqual(
            (r.known_cost, r.actual_unit, r.completed, r.amount),
            (900, 9, 100, 840),
            r.warnings,
        )
        self.assertAlmostEqual((r.known_cost / r.amount - 1) * 100, 7.142857, places=6)
        self.assertEqual(
            (
                r.actual_material,
                r.actual_native,
                r.actual_machine,
                r.actual_labour,
                r.actual_overhead,
            ),
            (500, 260, 60, 40, 40),
        )
        self.assertEqual(r.actual_operation_ids.mapped("conversion"), [80, 180, 140])
        self.assertEqual(
            r.actual_operation_ids[-1].cumulative,
            400 + sum(r.actual_operation_ids.mapped("direct")),
        )

    def test_future_timer_and_blank_policy(self):
        self.bom.operation_ids[1:].unlink()
        mo, roll = self.start()
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.policy(roll, reason="   ")
        self.finish(mo)
        self.timer(mo.workorder_ids, datetime(2099, 1, 1))
        roll.action_calculate_actual()
        self.assertIn("Future productivity", roll.warnings)
        self.assertEqual(roll.actual_conversion, 0)
        self.assertFalse(roll.has_unit)
        self.assertFalse(roll.reconciled)
        with self.assertRaises(ValidationError):
            roll.action_submit()

    def test_cancelled_incurred_cost(self):
        self.bom.operation_ids[1:].unlink()
        mo, roll = self.start()
        self.timer(mo.workorder_ids, minutes=30)
        roll.action_calculate_actual()
        self.assertEqual(roll.known_cost, 40)
        mo.action_cancel()
        roll.action_calculate_actual()
        self.assertEqual(roll.known_cost, 40)
        self.assertFalse(roll.has_unit)
        self.assertIn("Cancelled", roll.warnings)

    def test_people(self):
        self.rate(machine=40, fixed=0, overhead=10).action_approve()
        mo, r = self.start()
        w = mo.workorder_ids[-1]
        self.timer(w, minutes=30)
        self.timer(w, T + timedelta(minutes=15), 15)
        self.timer(w, T + timedelta(hours=2), 30)
        entry = self.person(w, "A")
        self.person(w, "B")
        for name, mins in [("a", 60), (" a ", 30), ("c", 0)]:
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.person(w, name, minutes=mins)
        r.action_calculate_actual()
        line = r.actual_operation_ids[-1]
        self.assertEqual(
            (
                line.machine_hours,
                line.person_hours,
                line.machine_cost,
                line.labour_cost,
                line.overhead_cost,
                line.total,
            ),
            (1, 2, 40, 40, 10, 90),
        )
        self.assertFalse(r.has_unit)
        with self.assertRaises(AccessError):
            entry.action_void()
        entry.with_user(self.manager).action_void()
        r.action_calculate_actual()
        self.assertEqual(r.actual_labour, 20)
        self.assertIn("Changed", r.freshness)

    def test_chain(self):
        self.bom.operation_ids[1:].unlink()
        mo, r = self.start(reference=True, batch_fee=100)
        chain = mo._split_productions(amounts={mo: [60, 40]})
        for i, m in enumerate(chain):
            self.finish(m)
            self.timer(m.workorder_ids, T + timedelta(days=i), 180 if not i else 120)
        for i in range(2):
            r.action_calculate_actual()
            self.assertEqual(
                (
                    r.completed,
                    r.actual_material,
                    r.actual_native,
                    r.actual_batch,
                    r.known_cost,
                    r.actual_unit,
                ),
                (100, 500, 400, 100, 1000, 10),
                r.warnings,
            )
            self.assertEqual(r.actual_order_ids.mapped("output"), [60, 40])
            self.assertEqual(r.quantity, 100)
        self.timer(chain[1].workorder_ids, T, 180)
        r.action_calculate_actual()
        self.assertFalse(r.has_unit)
        self.assertLessEqual(r.known_cost, 1000)

    def test_wip(self):
        self.bom.operation_ids[1:].unlink()
        mo, r = self.start(reference=True)
        chain = mo._split_productions(amounts={mo: [40, 60]})
        self.finish(mo)
        self.timer(mo.workorder_ids, minutes=150)
        self.timer(chain[1].workorder_ids, T + timedelta(days=1), 150)
        r.action_calculate_actual()
        self.assertEqual((r.completed, r.remaining, r.known_cost), (40, 60, 600))
        self.assertTrue(r.wip)
        self.assertFalse(r.has_unit)

    def test_prices(self):
        self.bom.operation_ids.unlink()
        self.bom.bom_line_ids.product_qty = 10
        self.raw.standard_price = 5
        mo, r = self.start()
        self.finish(mo)
        self.raw.standard_price = 6
        with patch.object(Calculation, "has_valuation", return_value=False):
            r.action_calculate_actual()
            self.assertIn("Missing material", r.warnings)
            self.policy(r, reference=True)
            r.action_calculate_actual()
            self.assertEqual(
                (r.quality, r.known_cost, r.estimated_cost), ("estimated", 60, 60)
            )
        if "value" in mo.move_raw_ids._fields:
            self.assertEqual(mo.move_raw_ids.value, -50)
            r.action_calculate_actual()
            self.assertEqual(
                (r.quality, r.known_cost, r.estimated_cost),
                ("verified", 50, 0),
                r.warnings,
            )
            self.raw.standard_price = 0
            mo, r = self.start()
            self.finish(mo)
            r.action_calculate_actual()
            self.assertEqual(
                (r.quality, r.known_cost, r.has_unit), ("verified", 0, True), r.warnings
            )

    def test_rollback(self):
        mo, r = self.start()
        r.action_calculate_actual()
        ids = r.actual_ids.ids
        original = type(r)._replace_actual

        def fail_after_replace(record, rows, values):
            original(record, rows, values)
            raise ValidationError("failure")

        with (
            patch.object(
                type(r),
                "_replace_actual",
                autospec=True,
                side_effect=fail_after_replace,
            ),
            self.assertRaises(ValidationError),
        ):
            r.action_calculate_actual()
        self.assertEqual(ids, r.actual_ids.ids)
        with self.assertRaises(AccessError):
            r.with_user(self.operator).action_calculate_actual()
        for model in ("actual", "policy", "labour.entry"):
            obj = self.env["gt.mrp.cost." + model].with_user(self.operator)
            for call in (
                lambda obj=obj: obj.search([]),
                lambda obj=obj: obj.search_read([]),
                lambda obj=obj: obj._read_group([], [], ["__count"]),
            ):
                with self.assertRaises(AccessError):
                    call()
        with self.assertRaises(UserError):
            r.actual_ids.with_user(self.operator).export_data(["amount"])
        with self.assertRaises(AccessError):
            r.with_context(
                allowed_company_ids=[self.other.id]
            ).action_calculate_actual()
        mo.action_cancel()
        r.action_calculate_actual()
        self.assertFalse(r.has_unit)
        self.assertIn("Cancelled", r.warnings)

    def test_boundary_and_fallback(self):
        old = self.rate(
            end="2025-03-01", basis="labour", overhead=3.335, fixed=1
        ).with_user(self.manager)
        old.action_approve()
        self.rate(start="2025-03-02", machine=200).action_approve()
        mo, r = self.start()
        w = mo.workorder_ids[-1]
        self.timer(w, T.replace(hour=23, minute=30), 60)
        r.action_calculate_actual()
        self.assertIn("Rate boundary", r.warnings)
        self.assertIn("Missing labour", r.warnings)
        self.assertEqual(r.actual_operation_ids[-1].rate_id.id, old.id)
        self.assertEqual(r.operation_ids[-1].machine, 200)
        self.policy(r, crew=True)
        r.action_calculate_actual()
        self.assertEqual(
            (r.actual_machine, r.actual_labour, r.actual_overhead, r.estimated_cost),
            (60, 40, 7.67, 46.67),
        )
        self.assertTrue(r.has_estimates)
        self.timer(w, T, None)
        r.action_calculate_actual()
        self.assertIn("Open interval", r.warnings)
        self.assertFalse(r.has_unit)

    def test_material_assignment(self):
        self.bom.bom_line_ids.operation_id = self.bom.operation_ids[0]
        dozen = self.env["uom.uom"].create(
            {
                "name": "Dozen sheets",
                "relative_uom_id": self.raw.uom_id.id,
                "relative_factor": 12,
            }
        )
        mo, r = self.start(reference=True)
        move = mo.move_raw_ids
        move.write(
            {
                "uom_id": dozen.id,
                "product_uom_qty": 10,
                "workorder_id": mo.workorder_ids[0].id,
            }
        )
        self.finish(mo)
        r.action_calculate_actual()
        self.assertEqual(
            (
                r.actual_material_ids.quantity,
                r.actual_material,
                r.actual_operation_ids[0].direct,
            ),
            (120, 600, 600),
        )
        self.assertEqual(r.known_cost, 600)

    def test_byproduct(self):
        product = self.env["product.product"].create({"name": "Residue"})
        self.env["mrp.bom.byproduct"].create(
            {"bom_id": self.bom.id, "product_id": product.id, "product_qty": 10}
        )
        mo, r = self.start(reference=True)
        self.finish(mo)
        r.action_calculate_actual()
        self.assertEqual(
            (r.quality, r.completed, r.has_unit), ("unsupported", 100, False)
        )

    def test_substitute_and_return(self):
        self.bom.operation_ids.unlink()
        mo, r = self.start(reference=True)
        substitute = self.env["product.product"].create(
            {"name": "Substitute", "standard_price": 4}
        )
        move = mo.move_raw_ids
        move.write({"product_id": substitute.id})
        self.finish(mo)
        reversal = self.env["stock.move"].create(
            {
                "product_id": substitute.id,
                "product_uom_qty": 10,
                "location_id": move.location_dest_id.id,
                "location_dest_id": move.location_id.id,
                "origin_returned_move_id": move.id,
                "uom_id": move.uom_id.id,
            }
        )
        reversal._action_confirm(merge=False)
        reversal.quantity = 10
        reversal.picked = True
        reversal._action_done()
        r.action_calculate_actual()
        self.assertEqual(r.actual_material_ids.mapped("quantity"), [100, -10])
        self.assertEqual(
            r.variance_ids.filtered(lambda x: x.category == "Substitution").difference,
            -140,
        )
        self.assertEqual(r.variance, -140)
        self.assertEqual(
            (r.materials, r.actual_material, r.known_cost), (500, 360, 360), r.warnings
        )
        self.assertFalse(r.actual_material_ids.workorder_id)
        self.assertEqual(r.actual_material_ids.product_id.id, substitute.id)

    def test_source_guards(self):
        mo, r = self.start(reference=True)
        self.finish(mo)
        r.action_calculate_actual()
        self.assertEqual(
            r.verified_cost, 500 if "value" in mo.move_raw_ids._fields else 0
        )
        self.assertEqual(len(r.actual_material_ids), 1)
        engine = Calculation(r, mo.with_user(self.analyst))
        engine.run()
        for move, raw in [(mo.move_raw_ids, True), (mo.move_finished_ids, False)]:
            with self.assertRaises(ValidationError):
                engine.movement(move, move, raw, 1)
        for row in (r.actual_ids, r):
            with self.assertRaises(AccessError):
                row.with_user(self.manager).with_context(import_file=True).write(
                    {"amount": 42}
                )
        self.manager.sudo().write({"company_ids": [(4, self.other.id)]})
        for row in (
            r,
            r.actual_ids,
            self.env["gt.mrp.cost.policy"].search([("rollup_id", "=", r.id)]),
        ):
            foreign = row.with_user(self.manager).with_context(
                allowed_company_ids=[self.other.id]
            )
            with self.assertRaises(AccessError):
                foreign.read(["company_id"])
            self.assertFalse(foreign.search([("id", "in", row.ids)]))
        with self.assertRaises(AccessError):
            r.with_user(self.manager).with_context(
                allowed_company_ids=[self.other.id]
            ).action_calculate_actual()

    def test_display_ties_and_rounding(self):
        self.bom.operation_ids.write({"sequence": 10})
        self.rate(machine=1.005, labour=0, overhead=1.005, fixed=0).action_approve()
        mo, r = self.start()
        for wo in mo.workorder_ids:
            self.timer(wo)
        r.action_calculate_actual()
        lines = r.actual_operation_ids
        self.assertEqual(lines.mapped("workorder_id").ids, sorted(mo.workorder_ids.ids))
        # The hours overlap across three different centers, with no dependency inferred.
        self.assertEqual(sum(lines.mapped("machine_hours")), 3)
        self.assertEqual(
            (r.actual_machine, r.actual_overhead, r.actual_conversion),
            (1.01, 1.01, 202.02),
        )
        self.assertEqual(lines[-1].cumulative, 202.02)
        self.assertEqual(r.known_cost, 202.02)
