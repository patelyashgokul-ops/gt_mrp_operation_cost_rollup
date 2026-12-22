from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

MANAGER = 'gt_mrp_operation_cost_rollup.group_manager'
ANALYST = 'gt_mrp_operation_cost_rollup.group_analyst'
METHODS = [('native', 'Native reference'), ('detail', 'Detailed analytical')]


def require_manager(env):
    if not env.user.has_group(MANAGER):
        raise AccessError('Manufacturing Cost Manager required.')


class Profile(models.Model):
    _name = 'gt.mrp.cost.profile'
    _description = 'Work Center Cost Profile'
    _check_company_auto = True

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda s: s.env.company, required=True)
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id', store=True)
    workcenter_id = fields.Many2one('mrp.workcenter', required=True, check_company=True, ondelete='restrict')
    method = fields.Selection(METHODS, required=True, default='native',
        help='Detailed rates replace the entire native charge. Native uses only the Odoo estimate.')
    rate_ids = fields.One2many('gt.mrp.cost.rate', 'profile_id', copy=False)
    notes = fields.Text()
    status = fields.Char(compute='_status')
    _active_center = models.UniqueIndex('(company_id, workcenter_id) WHERE active')

    @api.constrains('workcenter_id', 'company_id')
    def _check_center(self):
        for p in self:
            if p.company_id not in self.env.companies or p.workcenter_id.company_id != p.company_id:
                raise ValidationError('Select a work center belonging to the enabled company.')

    def write(self, vals):
        if {'workcenter_id', 'company_id', 'method', 'currency_id'} & vals.keys():
            raise ValidationError('Archive and replace the profile to change its scope or method.')
        return super().write(vals)

    def _rate_at(self, day):
        self.ensure_one()
        return self.rate_ids.filtered(lambda r: r.state == 'approved' and r.start <= day
                                      and (not r.end or day <= r.end))

    @api.depends('rate_ids.state', 'rate_ids.start', 'rate_ids.end', 'method', 'workcenter_id.costs_hour')
    def _status(self):
        for p in self:
            ready = (p.workcenter_id.costs_hour > 0 if p.method == 'native'
                     else p._rate_at(fields.Date.today()))
            p.status = 'Configured' if ready else 'Missing rate today'
