{
    'name': 'Manufacturing Operation Cost Rollup',
    'summary': 'Compare frozen manufacturing estimates with traceable batch costs',
    'version': '20.0.5.0.0',
    'author': 'Golok Technology',
    'support': 'patelyash.gokul@gmail.com',
    'category': 'Manufacturing',
    'license': 'OPL-1',
    'price': 139.0,
    'currency': 'USD',
    'images': ['static/description/cover.png'],
    'description': 'Track operation costs, explain manufacturing variances and preserve approved cost history. Historical material valuation requires compatible stock valuation data.',
    'depends': ['mrp', 'base_report_wkhtmltox'],
    'assets': {'web.assets_backend': ['gt_mrp_operation_cost_rollup/static/src/*']},
    'data': [
        'security/cost_security.xml',
        'security/ir.access.csv',
        'views/cost_profile_views.xml',
        'views/cost_rate_views.xml',
        'views/cost_rollup_views.xml',
        'views/mrp_production_views.xml',
        'views/cost_menus.xml',
        'views/actual.xml',
        'views/review.xml',
        'views/reporting.xml',
        'report/cost.xml',
    ],
    'application': True,
    'installable': True,
    'auto_install': False,
}



