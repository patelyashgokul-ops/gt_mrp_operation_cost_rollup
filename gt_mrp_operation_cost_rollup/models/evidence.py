from math import isfinite

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .cost_profile import require_manager


class Policy(models.Model):
    _name = "gt.mrp.cost.policy"
    _description = "Batch costing instructions"
    _order = "id desc"
    _rec_name = "rollup_id"

    rollup_id = fields.Many2one("gt.mrp.cost.rollup", required=True, index=True)
    company_id = fields.Many2one(related="rollup_id.company_id", store=True)
    currency_id = fields.Many2one(related="rollup_id.currency_id")
    batch_fee = fields.Monetary("Fixed original batch overhead")
    reference = fields.Boolean("Allow current material price estimate")
    crew = fields.Boolean("Allow planned crew estimate")
    performance = fields.Boolean("Include performance loss", default=True)
    multiple = fields.Boolean("Machine identity ambiguous")
    reason = fields.Char(required=True)

    @api.model_create_multi
    def create(self, vals_list):
        require_manager(self.env)
        records = super().create(vals_list)
        for rec in records:
            rec.rollup_id.check_access("read")
            if not rec.reason or not rec.reason.strip():
                raise ValidationError("Document the batch costing instructions.")
            if rec.rollup_id.parent_id:
                raise ValidationError("Set batch instructions on the original rollup.")
            if (
                rec.company_id not in self.env.companies
                or not isfinite(rec.batch_fee)
                or rec.batch_fee < 0
            ):
                raise ValidationError("Check batch fee and company.")
        records.rollup_id._signal_evidence()
        return records

    def write(self, vals):
        raise AccessError("Record a new batch policy to supersede this one.")

    def unlink(self):
        raise AccessError("Batch instructions are permanent.")


class Labour(models.Model):
    _name = "gt.mrp.cost.labour.entry"
    _description = "Supplemental person time"
    _rec_name = "operator"

    workorder_id = fields.Many2one(
        "mrp.workorder", required=True, index=True, ondelete="restrict"
    )
    production_id = fields.Many2one(related="workorder_id.production_id", store=True)
    company_id = fields.Many2one(related="production_id.company_id", store=True)
    operator = fields.Char(required=True, index=True)
    start = fields.Datetime(required=True)
    finish = fields.Datetime(required=True)
    hours = fields.Float(compute="_hours", store=True)
    evidence = fields.Char(required=True)
    voided = fields.Boolean(readonly=True, copy=False)

    @api.depends("start", "finish")
    def _hours(self):
        for r in self:
            r.hours = (
                (r.finish - r.start).total_seconds() / 3600
                if r.start and r.finish
                else 0
            )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if set(vals) - {"workorder_id", "operator", "start", "finish", "evidence"}:
                raise AccessError(
                    "Only work order, operator, interval and evidence may be supplied."
                )
            vals.update(
                operator=(vals.get("operator") or "").strip().casefold(), voided=False
            )
        records = super().create(vals_list)
        records.workorder_id.check_access("read")
        records.production_id.check_access("read")
        for r in records:
            if (
                not r.operator
                or not r.evidence.strip()
                or r.finish <= r.start
                or r.finish > fields.Datetime.now()
                or r.company_id not in self.env.companies
                or r.workorder_id.company_id != r.company_id
            ):
                raise ValidationError(
                    "Check operator, company, evidence and completed interval."
                )
            # Force concurrent inserts for this company/operator to conflict under repeatable read.
            self.env.cr.execute(
                """INSERT INTO gt_mrp_cost_operator_lock (company_id, name)
                VALUES (%s,%s) ON CONFLICT (company_id,name) DO UPDATE SET name=excluded.name""",
                (r.company_id.id, r.operator),
            )
            if self.search_count(
                [
                    ("id", "!=", r.id),
                    ("company_id", "=", r.company_id.id),
                    ("operator", "=", r.operator),
                    ("voided", "=", False),
                    ("start", "<", r.finish),
                    ("finish", ">", r.start),
                ]
            ):
                raise ValidationError("Overlapping operator evidence.")
        records._notify_rollups()
        return records

    def _notify_rollups(self):
        orders = self.production_id.sudo()
        members = orders | orders.production_group_id.production_ids
        members.gt_cost_ids.filtered(lambda r: r.kind == "original")._signal_evidence()

    def write(self, vals):
        require_manager(self.env)
        if vals != {"voided": True} or any(self.mapped("voided")):
            raise AccessError("Void once and record a replacement.")
        result = super().write({"voided": True})
        self._notify_rollups()
        return result

    def action_void(self):
        return self.write({"voided": True})

    def unlink(self):
        raise AccessError("Void evidence instead.")


class OperatorLock(models.Model):
    _name = "gt.mrp.cost.operator.lock"
    _description = "Operator interval serialization"
    _log_access = False
    company_id = fields.Many2one("res.company", required=True)
    name = fields.Char(required=True)
    _key = models.Constraint("UNIQUE(company_id,name)", "Duplicate operator key.")
