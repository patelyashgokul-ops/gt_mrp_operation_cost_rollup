from odoo.exceptions import AccessError
from .common import CostCase, PREFIX


class TestSecurity(CostCase):
    def test_operator(self):
        mo = self.order()
        mo.with_user(self.operator).action_confirm()
        with self.assertRaises(AccessError):
            mo.with_user(self.operator).read(['gt_cost_ids'])
        with self.assertRaises(AccessError):
            mo.with_user(self.operator).action_open_gt_cost()
        roll = self.roll(mo)
        with self.assertRaises(AccessError):
            roll.with_user(self.operator).read(['amount'])
        for item in (roll, roll.operation_ids, roll.material_ids, roll.source_ids):
            with self.assertRaises(AccessError):
                item.with_user(self.manager).with_context(import_file=True).write({'amount': 1})
            with self.assertRaises(AccessError):
                item.sudo().unlink()
            with self.assertRaises(AccessError):
                item.with_user(self.manager).create({})

    def test_company(self):
        p = self.env['gt.mrp.cost.profile'].sudo().with_company(self.other).create(
            dict(name='Foreign', workcenter_id=self.foreign.id))
        for user in (self.analyst, self.manager):
            with self.assertRaises(AccessError):
                p.with_user(user).with_context(allowed_company_ids=[self.env.company.id]).read(['name'])
        with self.assertRaises(AccessError):
            p.with_user(self.manager).with_context(allowed_company_ids=[self.env.company.id]).write({'name': 'X'})

    def test_views(self):
        mo = self.order()
        mo.action_confirm()
        view = self.env.ref('mrp.mrp_production_form_view')
        for user in (self.operator, self.analyst):
            arch = mo.with_user(user).get_view(view.id, 'form')['arch']
            self.assertEqual('action_open_gt_cost' in arch, user == self.analyst)
        self.assertEqual(mo.with_user(self.analyst).action_open_gt_cost()['res_id'], self.roll(mo).id)
        for name in ('profile', 'rate', 'rollup'):
            model = self.env['gt.mrp.cost.' + name].with_user(self.manager)
            for kind in ('list', 'form'):
                self.assertIn('<' + kind, model.get_view(self.env.ref(PREFIX + name + '_' + kind).id, kind)['arch'])

    def test_foreign_ledger(self):
        mo = self.order()
        mo.action_confirm()
        roll = self.roll(mo)
        self.manager.sudo().write({'company_ids': [(4, self.other.id)]})
        for row in (roll, roll.material_ids, roll.operation_ids, roll.source_ids):
            with self.assertRaises(AccessError):
                row.with_user(self.manager).with_context(allowed_company_ids=[self.other.id]).read(['amount'])
