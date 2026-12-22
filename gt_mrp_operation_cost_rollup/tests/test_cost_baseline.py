import logging
from unittest.mock import patch
from .common import CostCase


class TestBaseline(CostCase):
    def test_sample(self):
        rate = self.rate(end='2030-01-01')
        rate.action_approve()
        mo = self.order()
        moves = mo.move_raw_ids | mo.move_finished_ids
        mo.with_user(self.operator).action_confirm()
        roll = self.roll(mo)
        self.assertTrue(roll.complete, roll.issue)
        self.assertEqual(roll.currency_id.name, 'USD')
        self.assertEqual(roll.materials, 500)
        self.assertEqual(roll.material_ids.quantity, 100)
        self.assertEqual(roll.operation_ids.mapped('amount'), [80, 120, 140])
        pack = roll.operation_ids[-1]
        self.assertEqual((pack.minutes, pack.machine_hours, pack.person_hours), (60, 1, 2))
        self.assertEqual((pack.machine_cost, pack.labour_cost, pack.overhead_cost), (60, 40, 40))
        self.assertEqual(len(roll.source_ids), 5)
        self.assertEqual(moves, mo.move_raw_ids | mo.move_finished_ids)
        self.assertEqual(self.raw.standard_price, 5)
        control = self.order()
        with patch.object(type(control), '_capture_gt_cost'):
            control.with_user(self.operator).action_confirm()
        reference = control.move_raw_ids | control.move_finished_ids
        for field in ('quantity', 'product_uom_qty', 'state', 'picked', 'value'):
            if field in moves._fields:
                self.assertEqual(moves.mapped(field), reference.mapped(field))
        self.assertEqual((roll.amount, roll.unit_cost), (840, 8.4))
        self.centers[0].costs_hour = 200
        self.bom.bom_line_ids.product_qty = 400
        self.rate(start='2030-01-02', machine=300).action_approve()
        self.env.invalidate_all()
        self.assertEqual((roll.amount, roll.unit_cost), (840, 8.4))
        logging.getLogger(__name__).info('USD 500 + 80 + 120 + 100 + 40 = %s, unit %s after changes',
                                         roll.amount, roll.unit_cost)

    def test_batch_and_gaps(self):
        a, b = self.order(), self.order()
        (a | b).action_confirm()
        a.action_confirm()
        for mo in (a, b):
            self.assertEqual(mo.state, 'confirmed')
            self.assertIn('Missing approved rate', self.roll(mo).issue)
            self.assertFalse(self.roll(mo).complete)

    def test_legacy(self):
        mo = self.order()
        with patch.object(type(mo), '_capture_gt_cost'):
            mo.action_confirm()
        mo.action_confirm()
        self.assertFalse(self.roll(mo))

    def test_zero_output(self):
        from ..models.mrp_production import estimated_unit_cost
        self.assertIsNone(estimated_unit_cost(840, 0))

    def test_uom_and_explicit_zero(self):
        self.rate(machine=0, labour=0, overhead=0, fixed=0).action_approve()
        mo = self.order()
        dozen = self.env['uom.uom'].create(dict(name='Twelve', relative_uom_id=self.raw.uom_id.id,
                                                  relative_factor=12))
        mo.move_raw_ids.write(dict(uom_id=dozen.id, product_uom_qty=2))
        mo.action_confirm()
        roll = self.roll(mo)
        self.assertTrue(roll.complete, roll.issue)
        self.assertEqual(roll.material_ids.unit_cost, 60)
        self.assertEqual(roll.materials, 120)
        self.assertEqual(roll.operation_ids[-1].amount, 0)

    def test_boundary(self):
        self.rate(end='2030-01-01').action_approve()
        mo = self.order()
        mo.date_start = '2030-01-01 23:30:00'
        mo.action_confirm()
        self.assertIn('spans rate boundary', self.roll(mo).issue)
