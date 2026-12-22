from odoo import Command
from odoo.tests.common import TransactionCase, new_test_user

PREFIX = 'gt_mrp_operation_cost_rollup.'


class CostCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.other = env['res.company'].create({'name': 'Second workshop'})
        cls.foreign = env['mrp.workcenter'].with_company(cls.other).create({'name': 'Remote'})
        for role in ('manager', 'analyst', 'operator'):
            groups = 'base.group_user,mrp.group_mrp_user'
            if role != 'operator':
                groups += ',' + PREFIX + 'group_' + role
            setattr(cls, role, new_test_user(env, context=dict(no_reset_password=True), login='gt167_' + role, groups=groups))
        cls.centers = env['mrp.workcenter'].create([
            dict(name=n, costs_hour=c) for n, c in [('Cut', 80), ('Machine', 120), ('Pack', 999)]])
        cls.profiles = env['gt.mrp.cost.profile'].with_user(cls.manager).create([
            dict(name=w.name, workcenter_id=w.id, method='detail' if w == cls.centers[-1] else 'native')
            for w in cls.centers])
        cls.rates = env['gt.mrp.cost.rate'].with_user(cls.manager)
        cls.output, cls.raw = env['product.product'].create([
            dict(name='Assembly'), dict(name='Sheet', standard_price=5)])
        cls.bom = env['mrp.bom'].create(dict(
            product_tmpl_id=cls.output.product_tmpl_id.id, product_qty=100,
            bom_line_ids=[Command.create(dict(product_id=cls.raw.id, product_qty=100))],
            operation_ids=[Command.create(dict(name=w.name, workcenter_id=w.id,
                                               sequence=i+1, time_cycle_manual=60))
                           for i, w in enumerate(cls.centers)]))

    def rate(self, **kw):
        vals = dict(profile_id=self.profiles[-1].id, start='2020-01-01',
                    machine=60, labour=20, operators=2, overhead=0, fixed=40, basis='machine', verified=True)
        return self.rates.create(dict(vals, **kw))

    def order(self):
        return self.env['mrp.production'].create(dict(
            product_id=self.output.id, product_qty=100, bom_id=self.bom.id))

    def roll(self, mo):
        return self.env['gt.mrp.cost.rollup'].with_user(self.analyst).search([('production_id', '=', mo.id)])
