from odoo import fields, models


class Material(models.Model):
    _name = 'gt.mrp.cost.material'
    _inherit = 'gt.mrp.cost.frozen'
    _description = 'Order-level Planned Material'

    rollup_id = fields.Many2one('gt.mrp.cost.rollup', required=True, index=True)
    move_id = fields.Many2one('stock.move')
    product_id = fields.Many2one('product.product')
    quantity = fields.Float()
    uom_id = fields.Many2one('uom.uom')
    unit_cost = fields.Float()
    priced_at = fields.Datetime()
    origin = fields.Char()
