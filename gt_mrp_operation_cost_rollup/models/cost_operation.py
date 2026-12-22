from odoo import fields, models
from .cost_profile import METHODS
from .cost_rate import BASES


class Operation(models.Model):
    _name = 'gt.mrp.cost.operation'
    _inherit = 'gt.mrp.cost.frozen'
    _description = 'Planned Operation'
    _order = 'sequence, id'

    rollup_id = fields.Many2one('gt.mrp.cost.rollup', required=True, index=True)
    workorder_id = fields.Many2one('mrp.workorder')
    operation_id = fields.Many2one('mrp.routing.workcenter')
    sequence = fields.Integer()
    workcenter_id = fields.Many2one('mrp.workcenter')
    method = fields.Selection(METHODS, string='Cost source')
    minutes = fields.Float('Expected minutes')
    machine_hours = fields.Float()
    person_hours = fields.Float()
    rate_id = fields.Many2one('gt.mrp.cost.rate')
    profile_id = fields.Many2one('gt.mrp.cost.profile')
    planned_start = fields.Datetime()
    planned_finish = fields.Datetime()
    rate_date = fields.Date()
    native = fields.Float('Native hourly rate')
    machine = fields.Float('Machine rate')
    labour = fields.Float('Labour rate')
    operators = fields.Integer()
    overhead = fields.Float('Overhead rate')
    fixed = fields.Float('Fixed overhead')
    basis = fields.Selection(BASES)
    machine_cost = fields.Float()
    labour_cost = fields.Float()
    overhead_cost = fields.Float()
