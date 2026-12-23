from math import isfinite

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .cost_profile import ANALYST, require_manager

PREFIX = "gt.mrp.cost."
LIMITS = ("absolute", "percent", "operation")


class Company(models.Model):
    _inherit = "res.company"
    gt_cost_threshold_ids = fields.One2many(
        PREFIX + "threshold", "company_id", groups=ANALYST, copy=False
    )


class Profile(models.Model):
    _inherit = PREFIX + "profile"
    override_operation = fields.Boolean("Override operation thresholds")
    warning_limit = fields.Monetary()
    critical_limit = fields.Monetary()

    @api.constrains("warning_limit", "critical_limit")
    def _limits(self):
        for p in self:
            validate(p.warning_limit, p.critical_limit)


def validate(low, high):
    if not (0 <= low <= high and isfinite(high)):
        raise ValidationError(
            "Enter finite nonnegative thresholds with warning at or below critical."
        )


class Threshold(models.Model):
    _name = PREFIX + "threshold"
    _description = "Cost thresholds and approval policy"
    _rec_name = "company_id"
    _one = models.Constraint("UNIQUE(company_id)", "One policy per company.")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    planned_batch = fields.Monetary("Planned overhead per new batch")
    allow_reference = fields.Boolean("Permit material reference estimates")
    allow_crew = fields.Boolean("Permit crew estimates")
    allow_native = fields.Boolean("Permit live native rate estimates")
    absolute = fields.Boolean("Total cost limit")
    absolute_warning = fields.Monetary()
    absolute_critical = fields.Monetary()
    percent = fields.Boolean("Percentage limit")
    percent_warning = fields.Float()
    percent_critical = fields.Float()
    operation = fields.Boolean("Conversion cost limit per operation")
    operation_warning = fields.Monetary()
    operation_critical = fields.Monetary()

    @api.constrains(
        "company_id",
        "planned_batch",
        *[k + x for k in LIMITS for x in ("_warning", "_critical")],
    )
    def _limits(self):
        require_manager(self.env)
        for p in self:
            if p.company_id not in self.env.companies:
                raise ValidationError("Enable the company first.")
            validate(0, p.planned_batch)
            for k in LIMITS:
                validate(p[k + "_warning"], p[k + "_critical"])

    def write(self, vals):
        require_manager(self.env)
        if "company_id" in vals:
            raise ValidationError("Company cannot change.")
        return super().write(vals)

    def _snapshot(self, profiles):
        return {
            "limits": {
                k: [self[k + "_warning"], self[k + "_critical"]]
                for k in LIMITS
                if self[k]
            },
            "overrides": {
                str(i): [p.warning_limit, p.critical_limit]
                for i, p in profiles.items()
                if p.override_operation
            },
            "permitted": [
                k for k in ("reference", "crew", "native") if self["allow_" + k]
            ],
        }


class Detail(models.AbstractModel):
    _name = PREFIX + "review.detail"
    _inherit = PREFIX + "frozen"
    _description = "Protected cost review detail"
    rollup_id = fields.Many2one(
        PREFIX + "rollup", required=True, index=True, ondelete="restrict"
    )
    production_id = fields.Many2one(related="rollup_id.production_id", store=True)
    revision = fields.Integer(related="rollup_id.revision", aggregator=None)
    scope = fields.Selection(related="rollup_id.scope")
    fingerprint = fields.Char(index=True)
    name = fields.Char(required=True)


class Variance(models.Model):
    _name = PREFIX + "variance"
    _inherit = PREFIX + "review.detail"
    _description = "Cost variance"
    _order = "id"
    category = fields.Char(index=True)
    operation_id = fields.Many2one(PREFIX + "operation")
    material_id = fields.Many2one(PREFIX + "material")
    workcenter_id = fields.Many2one("mrp.workcenter")
    product_id = fields.Many2one("product.product")
    comparable = fields.Float(aggregator="sum")
    actual = fields.Float(aggregator="sum")
    difference = fields.Float(aggregator="sum")
    percentage = fields.Char()
    planned_qty = fields.Float(aggregator=None)
    actual_qty = fields.Float(aggregator=None)
    planned_rate = fields.Float(aggregator=None)
    actual_rate = fields.Float(aggregator=None)
    split = fields.Boolean()
    base_delta = fields.Float("Time / efficiency / usage", aggregator=None)
    rate_delta = fields.Float("Rate / price", aggregator=None)
    sources = fields.Json()
    classification = fields.Char()
    explanation = fields.Text()
    reconciled = fields.Boolean(related="rollup_id.reconciled")
    quality = fields.Selection(related="rollup_id.quality")


class ExceptionRecord(models.Model):
    _name = PREFIX + "exception"
    _inherit = PREFIX + "review.detail"
    _description = "Cost exception"
    _unique = models.Constraint("UNIQUE(rollup_id,fingerprint)", "Duplicate exception.")
    category = fields.Char(index=True)
    severity = fields.Selection([("warning", "Warning"), ("critical", "Critical")])
    blocking = fields.Boolean()
    description = fields.Text()
    actual = fields.Float(aggregator="sum")
    difference = fields.Float(aggregator="sum")
    status = fields.Selection(
        [
            (k, k.title())
            for k in ("open", "assigned", "resolved", "acknowledged", "reopened")
        ],
        default="open",
        index=True,
    )
    reviewer_id = fields.Many2one("res.users")
    reason = fields.Text()
    resolved_by = fields.Many2one("res.users")
    resolved_at = fields.Datetime()
    detected = fields.Datetime(default=fields.Datetime.now)
    evidence = fields.Json()
    validation = fields.Char()

    def action_assign(self):
        self.ensure_one()
        return self.rollup_id._decide("assign", "", self)

    def action_acknowledge(self):
        self.ensure_one()
        return self.rollup_id._dialog("acknowledge", self)


class Log(models.Model):
    _name = PREFIX + "review.log"
    _inherit = PREFIX + "review.detail"
    _description = "Cost review event"
    _order = "id desc"
    member_key = fields.Char(index=True)
    local_production_id = fields.Many2one("mrp.production")
    actor = fields.Many2one("res.users", required=True, ondelete="restrict")
    stamp = fields.Datetime(default=fields.Datetime.now)
    previous = fields.Char()
    resulting = fields.Char()
    reason = fields.Text()
    evidence = fields.Json()


class Decision(models.TransientModel):
    _name = PREFIX + "decision"
    _description = "Document cost decision"
    rollup_id = fields.Many2one(PREFIX + "rollup", required=True)
    exception_id = fields.Many2one(PREFIX + "exception")
    order_id = fields.Many2one(PREFIX + "actual")
    decision = fields.Selection(
        [
            (k, k.title())
            for k in (
                "reject",
                "approve",
                "revise",
                "acknowledge",
                "local",
                "reject_member",
            )
        ],
        required=True,
    )
    reason = fields.Text(required=True)

    def action_confirm(self):
        self.ensure_one()
        self.check_access("read")
        if self.decision in ("local", "reject_member"):
            return self.rollup_id._decide(self.decision, self.reason, self.order_id)
        return self.rollup_id._decide(self.decision, self.reason, self.exception_id)
