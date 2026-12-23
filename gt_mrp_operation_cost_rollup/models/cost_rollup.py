from odoo import api, fields, models
from odoo.exceptions import AccessError


class Frozen(models.AbstractModel):
    _name = 'gt.mrp.cost.frozen'
    _description = 'Immutable estimate record'

    company_id = fields.Many2one('res.company', required=True, index=True)
    currency_id = fields.Many2one('res.currency', required=True)
    issue = fields.Text('Review reason')
    amount = fields.Float('Planned amount', aggregator=None)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError('Only manufacturing confirmation can capture estimates.')

    def _freeze(self, values):
        if not self.env.su:
            raise AccessError('Internal capture only.')
        return super().create(dict(values, company_id=self.env.company.id,
                                   currency_id=self.env.company.currency_id.id))

    def write(self, vals):
        raise AccessError('Frozen estimate.')

    def unlink(self):
        raise AccessError('Frozen estimate.')

    def export_data(self, fields_to_export):
        self.check_access('read')
        if self._name == 'gt.mrp.cost.rollup':
            self._guard_reporting()
        elif 'rollup_id' in self._fields:
            self.rollup_id._guard_reporting()
        return super().export_data(fields_to_export)


class Rollup(models.Model):
    _name = 'gt.mrp.cost.rollup'
    _inherit = 'gt.mrp.cost.frozen'
    _description = 'Manufacturing Cost Rollup'
    _order = 'captured desc, id desc'

    name = fields.Char(required=True)
    production_id = fields.Many2one('mrp.production', ondelete='set null')
    production_key = fields.Integer(required=True, aggregator=None)
    product_id = fields.Many2one('product.product')
    bom_id = fields.Many2one('mrp.bom')
    quantity = fields.Float(aggregator=None)
    uom_id = fields.Many2one('uom.uom')
    captured = fields.Datetime(required=True)
    origin = fields.Char(required=True)
    complete = fields.Boolean()
    revision = fields.Integer(default=1, aggregator=None)
    parent_id = fields.Many2one('gt.mrp.cost.rollup')
    kind = fields.Selection([('original', 'Original confirmation')], default='original', required=True)
    fingerprint = fields.Char(required=True)
    state = fields.Selection([('calculated', 'Calculated · frozen'), ('review', 'Incomplete · frozen')],
                             required=True)
    unit_cost = fields.Float(aggregator=None)
    materials = fields.Float('Order-level materials', aggregator=None)
    operations = fields.Float('Operations', aggregator=None)
    operation_ids = fields.One2many('gt.mrp.cost.operation', 'rollup_id')
    material_ids = fields.One2many('gt.mrp.cost.material', 'rollup_id')
    source_ids = fields.One2many('gt.mrp.cost.source', 'rollup_id')
    _original = models.UniqueIndex("(production_key) WHERE kind = 'original'")
    _revision = models.Constraint('UNIQUE(production_key, revision)', 'Duplicate estimate revision.')
