import math

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from .cost_profile import require_manager

BASES = [('machine', 'Machine hours'), ('labour', 'Person-hours')]
NUMBERS = ('machine', 'labour', 'overhead', 'fixed', 'operators')


class Rate(models.Model):
    _name = 'gt.mrp.cost.rate'
    _description = 'Operation Rate Version'
    _order = 'start desc, id desc'
    _rec_name = 'start'
    # The profile supplies company_id. Odoo's automatic company domain would
    # require a company before the first selection. _check_version and the
    # profile record rule enforce enabled companies on the server.
    profile_id = fields.Many2one('gt.mrp.cost.profile', required=True, ondelete='restrict',
                                 domain=[('method', '=', 'detail')])
    company_id = fields.Many2one(related='profile_id.company_id', store=True)
    currency_id = fields.Many2one(related='profile_id.currency_id', store=True)
    start = fields.Date('Effective from', required=True)
    end = fields.Date('Through (inclusive)')
    machine = fields.Float('Machine / hour', required=True)
    labour = fields.Float('Labour / person-hour', required=True)
    operators = fields.Integer('Planned operators', required=True, default=1)
    overhead = fields.Float('Overhead / hour', required=True)
    fixed = fields.Float('Fixed overhead per operation', required=True)
    basis = fields.Selection(BASES, required=True)
    verified = fields.Boolean('All rates including zeros explicitly configured', copy=False)
    notes = fields.Text()
    state = fields.Selection([('draft', 'Draft'), ('approved', 'Approved')],
                             required=True, default='draft', readonly=True, copy=False)
    approved_by = fields.Many2one('res.users', readonly=True, copy=False)
    approved_at = fields.Datetime(readonly=True, copy=False)

    def _validate_input(self, vals):
        require_manager(self.env)
        if {'state', 'approved_by', 'approved_at', 'company_id', 'currency_id'} & vals.keys():
            raise AccessError('Approval and company fields are system managed.')
        for key in NUMBERS:
            if key in vals:
                value = vals[key]
                if (type(value) not in (int, float) or value < 0 or value > 1.7976931348623157e308 or not math.isfinite(value)
                        or key == 'operators' and (not 1 <= value <= 2147483647 or int(value) != value)):
                    raise ValidationError('Invalid rate or operator count.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._validate_input(vals)
            if not set(NUMBERS) <= vals.keys():
                raise ValidationError('Enter all rates explicitly, including zero values.')
            vals.update(state='draft', approved_by=False, approved_at=False)
        return super().create(vals_list)

    @api.constrains('profile_id', 'start', 'end', *NUMBERS, 'basis')
    def _check_version(self):
        for r in self:
            if (r.profile_id.method != 'detail' or r.company_id not in self.env.companies
                    or r.end and r.end < r.start):
                raise ValidationError('Check the detailed profile, company and effective dates.')

    def _lock_drafts(self):
        self.check_access('write')
        self.lock_for_update()
        if any(r.state != 'draft' for r in self):
            raise ValidationError('Approved versions are frozen.')

    def write(self, vals):
        self._validate_input(vals)
        self._lock_drafts()
        return super().write(vals)

    def unlink(self):
        self._lock_drafts()
        return super().unlink()

    def action_approve(self):
        self.ensure_one()
        require_manager(self.env)
        self._lock_drafts()
        if not self.verified or not self.profile_id.active:
            raise ValidationError('Verify all amounts and activate the profile first.')
        # A real parent row update forces stale repeatable-read transactions to retry.
        self.env.cr.execute('UPDATE gt_mrp_cost_profile SET write_date = NOW() WHERE id = %s',
                            [self.profile_id.id])
        self.profile_id.invalidate_recordset(['write_date', 'rate_ids'])
        domain = [('profile_id', '=', self.profile_id.id), ('state', '=', 'approved'),
                  '|', ('end', '=', False), ('end', '>=', self.start)]
        if self.end:
            domain.append(('start', '<=', self.end))
        if self.search_count(domain):
            raise ValidationError('Approved rate periods overlap.')
        return super().write(dict(state='approved', approved_by=self.env.uid,
                                  approved_at=fields.Datetime.now()))
