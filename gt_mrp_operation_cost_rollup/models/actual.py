import json

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .cost_profile import ANALYST
from .cost_rollup import Frozen
from .cost_source import digest
from .engine import Calculation


class Line(models.Model):
    _name = "gt.mrp.cost.actual"
    _inherit = "gt.mrp.cost.source"
    _description = "Actual cost source and allocation"
    _order = "id"

    component = fields.Selection(
        selection_add=[
            (k, k.title()) for k in ("time", "labour", "output", "overhead", "policy")
        ],
        ondelete={
            k: "cascade" for k in ("time", "labour", "output", "overhead", "policy")
        },
    )
    production_id = fields.Many2one("mrp.production", index=True)
    workorder_id = fields.Many2one("mrp.workorder")
    workcenter_id = fields.Many2one("mrp.workcenter")
    plan_id = fields.Many2one("gt.mrp.cost.operation")
    product_id = fields.Many2one("product.product")
    move_id = fields.Many2one("stock.move")
    rate_id = fields.Many2one("gt.mrp.cost.rate", string="Rate version")
    rate_date = fields.Date()
    origin = fields.Char()
    basis = fields.Char()
    estimated = fields.Boolean()
    amount = fields.Float("Known amount", aggregator=None)
    _unique_source = models.Constraint(
        "UNIQUE(rollup_id,model_name,source_key,component,basis)",
        "Duplicate calculation source.",
    )
    planned = fields.Float(aggregator=None)
    minutes = fields.Float(aggregator=None)
    machine_hours = fields.Float(aggregator=None)
    person_hours = fields.Float(aggregator=None)
    machine_cost = fields.Float(aggregator=None)
    labour_cost = fields.Float(aggregator=None)
    overhead_cost = fields.Float(aggregator=None)
    native_cost = fields.Float(aggregator=None)
    conversion = fields.Float(aggregator=None)
    direct = fields.Float(aggregator=None)
    total = fields.Float(aggregator=None)
    cumulative = fields.Float(aggregator=None)
    output = fields.Float(aggregator=None)
    material_cost = fields.Float(aggregator=None)
    batch_cost = fields.Float(aggregator=None)

    member_key = fields.Char(index=True)
    member_state = fields.Selection(
        [
            ("draft", "Ready"),
            ("pending", "Submitted"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
        ],
        compute="_member_state",
    )

    @api.depends("member_key", "rollup_id.log_ids")
    def _member_state(self):
        latest = {}
        for event in self.rollup_id.log_ids.sorted("id"):
            if event.member_key:
                latest[event.rollup_id.id, event.local_production_id.id] = event
        for row in self:
            event = latest.get((row.rollup_id.id, row.production_id.id))
            row.member_state = (
                event.resulting
                if event and event.member_key == row.member_key
                else "draft"
            )

    def action_submit_member(self):
        self.ensure_one()
        self.check_access("read")
        return self.rollup_id._decide("submit_member", "", self)

    def action_reject_member(self):
        self.ensure_one()
        self.check_access("read")
        dialog = self.rollup_id._dialog("reject_member")
        dialog["context"]["default_order_id"] = self.id
        return dialog

    def action_local_review(self):
        self.ensure_one()
        self.check_access("read")
        dialog = self.rollup_id._dialog("local")
        dialog["context"]["default_order_id"] = self.id
        return dialog


class Operation(models.Model):
    _inherit = "gt.mrp.cost.operation"
    actual_ids = fields.One2many(
        "gt.mrp.cost.actual", "plan_id", domain=[("component", "=", "operation")]
    )
    setup_minutes = fields.Float()
    execution_minutes = fields.Float()


class Actual(models.Model):
    _inherit = "gt.mrp.cost.rollup"
    actual_ids = fields.One2many("gt.mrp.cost.actual", "rollup_id")
    actual_operation_ids = fields.One2many(
        "gt.mrp.cost.actual", "rollup_id", domain=[("component", "=", "operation")]
    )
    actual_material_ids = fields.One2many(
        "gt.mrp.cost.actual", "rollup_id", domain=[("component", "=", "material")]
    )
    actual_overhead_ids = fields.One2many(
        "gt.mrp.cost.actual", "rollup_id", domain=[("component", "=", "overhead")]
    )
    actual_order_ids = fields.One2many(
        "gt.mrp.cost.actual", "rollup_id", domain=[("component", "=", "order")]
    )
    calculated_at = fields.Datetime()
    calculated_by = fields.Many2one("res.users")
    inputs_hash = fields.Char()
    freshness = fields.Char()
    production_state = fields.Selection(
        string="Production status", related="production_id.state", compute_sudo=False
    )
    quality = fields.Selection(
        [
            (k, k.title())
            for k in (
                "verified",
                "estimated",
                "incomplete",
                "unsupported",
                "provisional",
            )
        ]
    )
    warnings = fields.Text()
    unresolved = fields.Integer(aggregator=None)
    wip = fields.Boolean("WIP allocation unresolved")
    has_unit = fields.Boolean()
    has_estimates = fields.Boolean()
    known_cost = fields.Float(aggregator="sum")
    verified_cost = fields.Float(aggregator=None)
    estimated_cost = fields.Float(aggregator=None)
    actual_material = fields.Float("Material subtotal", aggregator=None)
    actual_machine = fields.Float(aggregator=None)
    actual_labour = fields.Float(aggregator=None)
    actual_native = fields.Float(aggregator=None)
    actual_overhead = fields.Float("Operation overhead", aggregator=None)
    actual_batch = fields.Float(aggregator=None)
    actual_conversion = fields.Float(aggregator=None)
    actual_unit = fields.Float(aggregator=None)
    completed = fields.Float(aggregator=None)
    remaining = fields.Float(aggregator=None)
    planned_overhead = fields.Float(aggregator=None)

    def action_calculate_actual(self):
        self.ensure_one()
        self.check_access("read")
        if (
            not self.env.user.has_group(ANALYST)
            or self.company_id not in self.env.companies
        ):
            raise AccessError("Enabled company and analyst access required.")
        root = self.production_id
        root.check_access("read")
        if (
            not root
            or root.company_id != self.company_id
            or self.kind not in ("original", "revision")
            or self.state not in ("review", "calculated")
            or root.state == "draft"
        ):
            raise ValidationError(
                "Select a confirmed order with its original baseline."
            )
        with self.env.cr.savepoint():
            roll = self.with_context({}, allowed_company_ids=[self.company_id.id])
            roll._lock_review()
            if any(row.member_state == "pending" for row in roll.actual_order_ids):
                raise ValidationError(
                    "Reject pending member submissions before recalculating."
                )
            if roll.review_state in ("approved", "pending"):
                raise ValidationError(
                    "Reject pending reviews or create a revision after approval."
                )
            chain = roll._chain()
            roll._lock_sources(chain)
            engine = Calculation(roll, chain)
            values = engine.run()
            assessment, fingerprint = roll._analyse(engine, values)
            values.update(
                inputs_hash=fingerprint,
                calculated_at=engine.now,
                calculated_by=self.env.uid,
                freshness="Changed inputs recalculated"
                if self.inputs_hash and self.inputs_hash != fingerprint
                else "Snapshot at calculation time",
            )
            roll.sudo()._replace_actual(engine.rows, values)
            roll._publish(assessment)
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "views": [(False, "form")],
            "name": "Manufacturing cost",
        }

    def _replace_actual(self, rows, values):
        if not self.env.su:
            raise AccessError("Internal calculation only.")
        lines = self.actual_ids
        super(Frozen, lines).unlink()
        records = []
        # Scope the approval to this member's source inputs, excluding chain display totals.
        members = {}
        for row in rows:
            members.setdefault(row["production_id"], []).append(
                {
                    k: v
                    for k, v in row.items()
                    if k not in ("source_date", "unit", "cumulative")
                }
            )
        for row in rows:
            if row["component"] == "order":
                row = dict(
                    row,
                    member_key=digest(
                        [self.fingerprint, members[row["production_id"]]]
                    ),
                )
            records.append(
                dict(
                    row,
                    payload=json.loads(json.dumps(row.get("payload", {}), default=str)),
                    rollup_id=self.id,
                    company_id=self.company_id.id,
                    currency_id=self.currency_id.id,
                    fingerprint=digest(row),
                )
            )
        super(Frozen, lines.browse()).create(records)
        super(Frozen, self).write(values)
