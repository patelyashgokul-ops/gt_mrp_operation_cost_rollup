import logging
from datetime import date, timedelta
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import new_test_user

from ..models.engine import Calculation
from ..models.reporting import ratio, totals
from . import test_review
from .common import PREFIX, CostCase


class TestReporting(CostCase):
    start = test_review.TestReview.start
    policy = test_review.TestReview.policy
    timer = test_review.TestReview.timer
    person = test_review.TestReview.person
    finish = test_review.TestReview.finish
    sample = test_review.TestReview.sample
    limits = test_review.TestReview.limits
    decide = test_review.TestReview.decide

    def overview(self, **kw):
        year = date.today().year
        filters = {
            "start": f"{year}-01-01",
            "end": f"{year}-12-31",
            "product": self.output.id,
        }
        return (
            self.env["gt.mrp.cost.rollup"]
            .with_user(self.analyst)
            .cost_overview(dict(filters, **kw))
        )

    def test_weighted(self):
        def row(plan, actual):
            return SimpleNamespace(
                comparable=plan, amount=plan, known_cost=actual, variance=actual - plan
            )

        self.assertEqual(totals([row(100, 120), row(900, 945)])["percent"], 6.5)
        self.assertIsNone(totals([row(0, 1)])["percent"])
        result = totals([row(100, 200), row(100, 60)])
        self.assertEqual(
            (result["plus"], result["minus"], result["net"]), (100, -40, 60)
        )
        self.assertEqual(ratio(100 + 1080, 10 + 90), 11.8)
        self.assertIsNone(ratio(1180, 0))

    def test_internal_user(self):
        user = new_test_user(self.env, login="gt167_internal", groups="base.group_user")
        mo = self.order()
        mo.action_confirm()
        record = self.roll(mo).with_user(user)
        for action in (
            lambda: record.search_read([], ["amount"]),
            lambda: record._read_group([], [], ["known_cost:sum"]),
            lambda: record.cost_overview({}),
            lambda: record.with_context(approved=True).action_calculate_actual(),
            record.action_history,
        ):
            with self.assertRaises(AccessError):
                action()

    def test_release_example(self):
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional valuation absent")
        self.limits(planned_batch=40, percent=True, percent_warning=5, percent_critical=10)
        self.profiles[1].active = False
        self.profiles.flush_recordset(["active"])
        profile = self.profiles.create(dict(name="Machining", method="detail",
                                            workcenter_id=self.centers[1].id))
        self.rate(profile_id=profile.id, labour=0, fixed=0).action_approve()
        self.rate(fixed=0).action_approve()
        self.bom.operation_ids[1].time_cycle_manual = 120
        mo, r = self.start(batch_fee=40)
        self.finish(mo)
        for wo, minutes in zip(mo.workorder_ids, (60, 180, 60)):
            self.timer(wo, minutes=minutes)
        for name in ("A", "B"):
            self.person(wo, name)
        r.action_calculate_actual()
        self.assertEqual((r.amount, r.unit_cost, r.known_cost, r.actual_unit), (840, 8.4, 900, 9))
        self.assertEqual(r.actual_operation_ids.mapped("conversion"), [80, 180, 100])
        self.assertEqual((r.actual_batch, r.actual_material, r.percentage), (40, 500, "7.142857%"))
        self.assertEqual(r.exception_ids.severity, "warning")
        r.action_submit()
        self.decide(r, "acknowledge", issue=r.exception_ids)
        self.decide(r)
        self.assertEqual(self.overview()["financial"]["ids"], r.ids)
        self.analyst.write({"group_ids": [Command.link(self.env.ref("base.group_allow_export").id)]})
        exported = r.export_data(["amount", "known_cost", "variance", "actual_unit"])
        self.assertEqual(list(map(float, exported["datas"][0])), [840, 900, 60, 9])

    def test_access(self):
        with self.assertRaises(AccessError):
            self.env["gt.mrp.cost.rollup"].with_user(self.operator).cost_overview({})
        for filters in ({"company": self.other.id}, {"center": self.foreign.id}):
            with self.assertRaises(AccessError):
                self.overview(**filters)
        for filters in (
            {"scope": "both"},
            {"quality": "any"},
            {"start": "bad"},
            {"end": "1900-01-01"},
            {"domain": []},
        ):
            with self.assertRaises(ValidationError):
                self.overview(**filters)
        self.assertFalse(self.overview()["financial"]["ids"])

    def test_estimated(self):
        test_review.TestReview.test_f(self)
        self.assertFalse(self.overview()["financial"]["ids"])
        data = self.overview(quality="estimated")["financial"]
        self.assertEqual(data["actual"], 200)
        content = (
            self.env["ir.actions.report"]
            .with_user(self.analyst)
            ._render_qweb_html(PREFIX + "cost_pdf", data["ids"])[0]
        )
        self.assertIn(b"Approved Management Estimate", content)

    def test_weighted_ledger(self):
        self.bom.operation_ids[1:].unlink()
        self.bom.bom_line_ids.unlink()
        self.centers[0].costs_hour = 60
        for planned, minutes in ((100, 120), (900, 945)):
            self.bom.operation_ids.time_cycle_manual = planned
            mo, roll = self.start()
            self.finish(mo)
            self.timer(mo.workorder_ids, minutes=minutes)
            roll.action_calculate_actual()
            roll.action_submit()
            self.decide(roll)
        result = self.overview()["financial"]
        self.assertEqual(
            (result["plan"], result["actual"], result["net"], result["percent"]),
            (1000, 1065, 65, 6.5),
        )

    def test_cohorts(self):
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional valuation absent")
        self.limits(allow_reference=True)
        self.bom.operation_ids[1:].unlink()
        self.centers[0].costs_hour = 60
        for amount, minutes in ((900, 400), (700, 200), (300, 0)):
            self.bom.bom_line_ids.product_qty = 100 if minutes else 60
            mo, roll = self.start()
            self.finish(mo)
            if minutes:
                self.timer(mo.workorder_ids, minutes=minutes)
            roll.action_calculate_actual()
            self.assertEqual(roll.known_cost, amount)
            if amount == 900:
                roll.action_submit()
                self.decide(roll)
            elif amount == 300:
                self.assertEqual(roll.quality, "incomplete")
        self.bom.operation_ids.unlink()
        self.bom.bom_line_ids.product_qty = 100
        mo, estimate = self.start(reference=True)
        self.finish(mo)
        with patch.object(Calculation, "has_valuation", return_value=False):
            estimate.action_calculate_actual()
            estimate.action_submit()
            self.decide(estimate, "acknowledge", issue=estimate.exception_ids)
            self.decide(estimate)
        data = self.overview()
        self.assertEqual(data["financial"]["actual"], 900)
        self.assertEqual(len(data["financial"]["ids"]), 1)
        self.assertEqual(self.overview(quality="estimated")["financial"]["actual"], 500)
        self.assertEqual(len(data["queues"][7]["ids"]), 2)
        for i in (1, 2):
            self.assertEqual(set(data["queues"][i]["ids"]), set(roll.exception_ids.ids))
        self.assertEqual(
            self.overview(start="2010-01-01", end="2010-12-31")["queues"][2]["ids"],
            data["queues"][2]["ids"],
        )

    def test_companies(self):
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional valuation absent")
        _, home = self.sample()
        home.action_submit()
        self.decide(home)
        self.other.currency_id = self.env.ref("base.EUR")
        self.manager.sudo().write({"company_ids": [Command.link(self.other.id)]})
        manager = (
            self.env["gt.mrp.cost.rollup"]
            .with_user(self.manager)
            .with_context(allowed_company_ids=[self.env.company.id, self.other.id])
        )
        other = manager.with_company(self.other)
        center = self.foreign
        center.costs_hour = 1200
        other.env["gt.mrp.cost.profile"].create(
            {
                "name": "Remote native",
                "method": "native",
                "workcenter_id": center.id,
                "company_id": self.other.id,
            }
        )
        bom = (
            self.env["mrp.bom"]
            .with_company(self.other)
            .create(
                {
                    "product_tmpl_id": self.output.product_tmpl_id.id,
                    "company_id": self.other.id,
                    "operation_ids": [
                        Command.create(
                            {
                                "name": "Remote setup",
                                "workcenter_id": center.id,
                                "time_cycle_manual": 60,
                            }
                        )
                    ],
                }
            )
        )
        mo = (
            self.env["mrp.production"]
            .with_company(self.other)
            .create(
                {
                    "product_id": self.output.id,
                    "product_qty": 1,
                    "bom_id": bom.id,
                    "company_id": self.other.id,
                }
            )
        )
        mo.action_confirm()
        self.finish(mo)
        self.timer(mo.workorder_ids)
        remote = other.search([("production_id", "=", mo.id)])
        remote.action_calculate_actual()
        remote.action_submit()
        remote._decide("approve", "Verified remote operation")
        self.assertEqual(remote.known_cost, 1200)
        with self.assertRaisesRegex(ValidationError, "different company currency"), self.env.cr.savepoint():
            self.other.currency_id = self.env.ref("base.USD")
            remote._decide("revise", "Currency change")
        user_b = new_test_user(
            self.env,
            login="gt167_remote_analyst",
            groups="base.group_user,mrp.group_mrp_user," + PREFIX + "group_analyst",
            company_id=self.other.id,
            company_ids=[Command.set(self.other.ids)],
        )
        year = date.today().year
        filters = {
            "product": self.output.id,
            "start": f"{year}-01-01",
            "end": f"{year}-12-31",
        }
        for company, currency, amount, user in (
            (self.env.company, "USD", 900, self.analyst),
            (self.other, "EUR", 1200, user_b),
        ):
            filters["company"] = company.id
            for model in (
                manager,
                manager.with_user(user).with_context(allowed_company_ids=company.ids),
            ):
                result = model.cost_overview(filters)
                self.assertEqual(
                    (result["code"], result["financial"]["actual"]), (currency, amount)
                )
        with self.assertRaises(AccessError):
            self.env["ir.actions.report"].with_user(self.analyst)._render_qweb_html(
                PREFIX + "cost_pdf", home.ids + remote.ids
            )
        with self.assertRaises(AccessError):
            remote.with_user(self.analyst).with_context(
                allowed_company_ids=self.env.company.ids
            ).export_data(["known_cost"])

    def test_order_overhead_attribution(self):
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional valuation absent")
        self.limits(planned_batch=40)
        self.rate(fixed=0).action_approve()
        self.centers[1].costs_hour = 60
        self.bom.operation_ids[1].time_cycle_manual = 120
        mo, r = self.start(batch_fee=40)
        self.finish(mo)
        for workorder, minutes in zip(mo.workorder_ids, (60, 180, 60)):
            self.timer(workorder, minutes=minutes)
        for person in ("a", "b"):
            self.person(mo.workorder_ids[-1], person)
        r.action_calculate_actual()
        r.action_submit()
        self.decide(r)
        self.assertEqual(
            (r.actual_material, r.actual_batch, r.actual_overhead), (500, 40, 0)
        )
        self.assertEqual(
            sorted(r.actual_operation_ids.mapped("conversion")), [80, 100, 180]
        )
        result = self.overview(center=self.centers[1].id)
        self.assertEqual(result["financial"]["actual"], 900)
        self.assertEqual([row["actual"] for row in result["centerRows"]], [180])
        self.assertEqual(sum(row["value"] for row in result["composition"]), 900)
        self.assertEqual(self.overview(product=self.raw.id)["financial"]["ids"], [])
        self.assertFalse(
            self.overview(start="2010-01-01", end="2010-01-01")["financial"]["ids"]
        )

    def test_analysis_safety(self):
        for model, safe in (
            ("rollup", {"comparable", "known_cost", "variance"}),
            ("variance", {"comparable", "actual", "difference"}),
        ):
            meta = self.env["gt.mrp.cost." + model].with_user(self.analyst).fields_get()
            sums = {
                key for key, field in meta.items() if field.get("aggregator") == "sum"
            }
            self.assertEqual(sums, safe)
        for key in ("cost", "variance"):
            report = self.env.ref(PREFIX + "print_" + key)
            self.assertFalse(report.attachment or report.attachment_use)
        mo, r = self.start()
        (self.operator | self.analyst).sudo().write(
            {"group_ids": [Command.link(self.env.ref("base.group_allow_export").id)]}
        )
        self.assertEqual(
            r.with_user(self.analyst).export_data(["name"])["datas"], [[r.name]]
        )
        with self.assertRaises(AccessError):
            mo.with_user(self.operator).export_data(["gt_cost_ids/known_cost"])
        with self.assertRaises(AccessError):
            r.with_user(self.operator).export_data(["variance_ids/actual"])

    def test_chain_reporting(self):
        test_review.TestReview.test_chain(self)
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional valuation absent")
        result = self.overview()["financial"]
        self.assertEqual(
            (len(result["ids"]), result["actual"], result["net"]), (1, 1000, 420)
        )
        self.assertFalse(self.overview(scope="individual")["financial"]["ids"])

    def test_revised_chain(self):
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional valuation absent")
        self.bom.operation_ids[1:].unlink()
        self.bom.operation_ids.time_cycle_manual = 340
        self.centers[0].costs_hour = 60
        mo, roll = self.start()
        chain = mo._split_productions(amounts={mo: [60, 40]})
        for i, member in enumerate(chain):
            self.finish(member)
            self.timer(
                member.workorder_ids, test_review.T + timedelta(days=i), [240, 160][i]
            )
            roll.action_calculate_actual()
            if not i:
                partial = self.overview()
                self.assertFalse(partial["financial"]["ids"])
                self.assertEqual(partial["queues"][4]["ids"], roll.ids)
        self.assertEqual(
            (roll.amount, roll.comparable, roll.known_cost), (840, 840, 900)
        )
        roll.action_submit()
        self.decide(roll)
        for member, value in zip(chain, [-312, -208]):
            member.move_raw_ids.value = value
        roll.action_check()
        self.assertEqual(self.overview()["queues"][5]["ids"], roll.ids)
        revised = roll.browse(self.decide(roll, "revise")["res_id"])
        revised.action_calculate_actual()
        self.assertEqual(sorted(revised.actual_order_ids.mapped("total")), [368, 552])
        revised.action_submit()
        self.decide(revised)
        result = self.overview()["financial"]
        self.assertEqual(result["ids"], revised.ids)
        self.assertEqual(
            (result["plan"], result["actual"], result["net"]), (840, 920, 80)
        )
        self.assertEqual(roll.known_cost, 900)
        self.assertEqual(
            chain[-1].with_user(self.analyst).action_open_gt_cost()["res_id"],
            revised.id,
        )

    def test_product_units(self):
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional valuation absent")
        self.bom.operation_ids[1:].unlink()
        self.centers[0].costs_hour = 60
        for qty, minutes in [(10, 50), (90, 630)]:
            mo = self.order()
            mo.product_qty = qty
            mo.action_confirm()
            self.finish(mo)
            self.timer(mo.workorder_ids, minutes=minutes)
            r = self.roll(mo)
            r.action_calculate_actual()
            r.action_submit()
            self.decide(r)
        row = self.overview()["productRows"][0]
        self.assertEqual(
            (row["qty"], row["actual"], row["unitCost"]), (100, 1180, 11.8)
        )

        # Exercise the guard at the unit-compatibility boundary.
        with patch.object(type(r.uom_id), "_has_common_reference", return_value=False):
            row = self.overview()["productRows"][0]
            self.assertIsNone(row["qty"])
            self.assertIsNone(row["unitCost"])
            self.assertIsNone(row["unitPlan"])

    def test_negative_material_adjustment(self):
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional valuation absent")
        self.bom.operation_ids[1:].unlink()
        mo, roll = self.start()
        self.finish(mo)
        self.timer(mo.workorder_ids)
        move = mo.move_raw_ids
        reversal = self.env["stock.move"].create(
            {
                "product_id": self.raw.id,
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

        # Simulate a historical valuation adjustment in the rollback fixture.
        reversal.value = 550
        roll.action_calculate_actual()
        roll.action_submit()
        self.decide(roll)
        result = self.overview()
        components = {line["label"]: line["value"] for line in result["composition"]}
        self.assertEqual(components["Materials"], -50)
        self.assertEqual(sum(components.values()), 30)
        self.assertEqual(result["financial"]["actual"], 30)
        self.assertEqual(result["financial"]["minus"], -550)
        self.assertEqual(result["financial"]["plus"], 0)
        self.assertEqual(result["negative"]["ids"], roll.ids)

    def test_reports(self):
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional valuation absent")
        mo, r = self.sample()
        with self.assertRaises(AccessError):
            r.with_user(self.operator).export_data(["known_cost"])
        self.manager.sudo().write({"company_ids": [(4, self.other.id)]})
        foreign = (
            self.env["ir.actions.report"]
            .with_user(self.manager)
            .with_context(allowed_company_ids=[self.other.id])
        )
        with self.assertRaises(AccessError):
            foreign._render_qweb_html(PREFIX + "cost_pdf", r.ids)
        renderer = self.env["ir.actions.report"].with_user(self.analyst)

        def html(key):
            return renderer._render_qweb_html(PREFIX + key + "_pdf", r.ids)[0].decode()

        self.assertIn("DRAFT", html("cost"))
        r.action_submit()
        self.assertEqual(self.overview()["queues"][0]["ids"], r.ids)
        self.decide(r)
        self.assertFalse(self.overview(quality="estimated")["financial"]["ids"])
        before = (
            r.write_date,
            mo.write_date,
            mo.move_raw_ids.value,
            self.raw.standard_price,
        )
        result = self.overview(center=self.centers[1].id)
        financial = result["financial"]
        self.assertEqual(
            (
                financial["ids"],
                financial["original"],
                financial["plan"],
                financial["actual"],
                financial["net"],
            ),
            (r.ids, 840, 840, 900, 60),
        )
        self.assertAlmostEqual(financial["percent"], 100 * 60 / 840)
        self.assertEqual(result["productRows"][0]["unitCost"], 9)
        self.assertEqual(result["trend"][0]["actual"], 900)
        self.assertEqual(result["centerRows"][0]["actual"], 180)
        self.assertEqual(result["operations"][0]["value"], 60)
        for key, target in (("drivers", 60), ("composition", 900)):
            self.assertAlmostEqual(sum(x["value"] for x in result[key]), target)
        for key in ("variance", "cost"):
            content = html(key)
            self.assertEqual("Variance Analysis" in content, key == "variance")
            self.assertEqual("Material consumption" in content, key == "cost")
            self.assertNotIn(">999.0<", content)
            for label in ("Approved Verified Actual", "840.00", "900.00", "60.00"):
                self.assertIn(label, content)
            with self.assertRaises(AccessError):
                renderer.with_user(self.operator)._render_qweb_html(
                    PREFIX + key + "_pdf", r.ids
                )
            with self.assertRaises(AccessError):
                renderer._render_qweb_html(PREFIX + key + "_pdf", r.ids + [999999999])
        self.assertEqual(
            before,
            (
                r.write_date,
                mo.write_date,
                mo.move_raw_ids.value,
                self.raw.standard_price,
            ),
        )
        mo.move_raw_ids.value = -520
        r.action_check()
        self.assertTrue(r.stale)
        new = r.browse(self.decide(r, "revise")["res_id"])
        new.action_calculate_actual()
        new.action_submit()
        self.decide(new)
        self.assertEqual(new.production_end, r.production_end)
        self.assertEqual(self.overview()["financial"]["actual"], 920)
        self.raw.standard_price = 42
        self.centers[0].costs_hour = 88
        self.profiles[-1].active = False
        self.profiles.flush_recordset(["active"])
        replacement = self.profiles.create(
            {
                "name": "New schedule",
                "workcenter_id": self.centers[-1].id,
                "method": "detail",
            }
        )
        self.rate(
            profile_id=replacement.id, machine=87, labour=32, overhead=15, fixed=7
        ).action_approve()
        self.limits(percent=True, percent_warning=1, percent_critical=2)
        self.assertIn("Historical revision", html("cost"))
        self.assertIn("900.00", html("variance"))
        self.assertEqual(r.known_cost, 900)
        start = perf_counter()
        count = self.env.cr.sql_log_count
        data = self.overview(product=None)
        logging.getLogger(__name__).info(
            "Overview %s effective, %s working, %s queries %.4fs",
            len(data["financial"]["ids"]),
            len(data["queues"][7]["ids"]),
            self.env.cr.sql_log_count - count,
            perf_counter() - start,
        )
