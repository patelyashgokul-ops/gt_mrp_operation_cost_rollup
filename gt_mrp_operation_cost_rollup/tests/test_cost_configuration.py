from odoo.tests import Form
from odoo.exceptions import AccessError, ValidationError
from .common import CostCase


class TestConfiguration(CostCase):
    def test_profiles(self):
        self.assertEqual(self.profiles[0].status, 'Configured')
        self.assertEqual(self.profiles[-1].status, 'Missing rate today')
        with self.assertRaises((ValidationError, AccessError)):
            self.profiles.create(dict(name='Invalid', workcenter_id=self.foreign.id))

    def test_invalid(self):
        for change in [dict(machine=-1), dict(fixed=float('nan')), dict(labour=float('inf')),
                       dict(operators=0), dict(operators=1.5), dict(end='2019-01-01'),
                       dict(profile_id=self.profiles[0].id)]:
            with self.assertRaises(ValidationError):
                self.rate(**change)
        with self.assertRaises(ValidationError):
            self.rates.create(dict(profile_id=self.profiles[-1].id))
        with self.assertRaises(AccessError):
            self.rate(state='approved')

    def test_versions(self):
        rate = self.rate(machine=0, verified=False, end='2030-01-01')
        with self.assertRaises(ValidationError):
            rate.action_approve()
        rate.verified = True
        with self.assertRaises(AccessError):
            rate.with_user(self.analyst).action_approve()
        rate.action_approve()
        self.assertEqual(rate.approved_by, self.manager)
        with self.assertRaises(ValidationError):
            self.rate(start='2030-01-01').action_approve()
        self.rate(start='2030-01-02').action_approve()
        with self.assertRaises(ValidationError):
            rate.machine = 1
        with self.assertRaises(ValidationError):
            rate.unlink()

    def test_rate_form(self):
        # Evaluate the actual selector on a new record, before company_id is set.
        domain = self.rates.fields_get(['profile_id'])['profile_id']['domain']
        self.assertEqual(domain, [('method', '=', 'detail')])
        choices = self.profiles.search(domain)
        self.assertIn(self.profiles[-1], choices)
        self.assertNotIn(self.profiles[0], choices)
        foreign = self.env['gt.mrp.cost.profile'].with_company(self.other).create(
            dict(name='Remote details', workcenter_id=self.foreign.id, method='detail'))
        self.assertNotIn(foreign, choices)
        with self.assertRaises((AccessError, ValidationError)), self.env.cr.savepoint():
            self.rate(profile_id=foreign.id)
        form = Form(self.rates)
        form.profile_id = self.profiles[-1]
        form.start = '2027-01-01'
        form.machine = 10
        form.labour = 0
        form.overhead = 0
        form.fixed = 0
        form.basis = 'machine'
        form.verified = True
        rate = form.save()
        rate.action_approve()
        self.assertEqual(rate.state, 'approved')
