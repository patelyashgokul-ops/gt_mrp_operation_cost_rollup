import logging
from datetime import date
from time import perf_counter
from types import SimpleNamespace

from odoo.exceptions import AccessError, ValidationError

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

    def test_chain_reporting(self):
        test_review.TestReview.test_chain(self)
        if "value" not in self.env["stock.move"]._fields:
            self.skipTest("Optional valuation absent")
        result = self.overview()["financial"]
        self.assertEqual(
            (len(result["ids"]), result["actual"], result["net"]), (1, 1000, 420)
        )
        self.assertFalse(self.overview(scope="individual")["financial"]["ids"])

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
