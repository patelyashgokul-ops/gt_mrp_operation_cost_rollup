import hashlib
import json

from odoo import fields, models
from odoo.exceptions import ValidationError


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


MODELS = {'material': 'stock.move', 'operation': 'mrp.workorder', 'order': 'mrp.production'}


class Source(models.Model):
    _name = 'gt.mrp.cost.source'
    _inherit = 'gt.mrp.cost.frozen'
    _description = 'Estimate Source Evidence'

    rollup_id = fields.Many2one('gt.mrp.cost.rollup', required=True, index=True)
    component = fields.Selection([(k, v) for k, v in MODELS.items()], required=True)
    model_name = fields.Char()
    source_key = fields.Integer()
    identity = fields.Char()
    source_date = fields.Datetime()
    quantity = fields.Float()
    unit = fields.Char()
    rate = fields.Float()
    fingerprint = fields.Char()
    notes = fields.Text()
    payload = fields.Json()

    def _evidence(self, component, record, data, quantity, unit, rate, notes):
        record.ensure_one()
        if record._name != MODELS[component] or record.company_id != self.env.company:
            raise ValidationError('Invalid estimate source.')
        payload = json.loads(json.dumps(dict(data, company_id=record.company_id.id,
                                             currency=record.company_id.currency_id.name), default=str))
        values = dict(component=component, model_name=record._name, source_key=record.id,
                      identity=record.display_name, source_date=record.write_date,
                      quantity=quantity, unit=unit, rate=rate, amount=data.get('amount'),
                      issue=data.get('issue'), notes=notes, payload=payload)
        return dict(values, fingerprint=digest(values))
