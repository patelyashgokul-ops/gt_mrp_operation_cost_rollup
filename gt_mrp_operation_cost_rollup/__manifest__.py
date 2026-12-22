{
    'name': 'Manufacturing Operation Cost Rollup',
    'summary': 'Compare frozen manufacturing estimates with traceable batch costs',
    'version': '20.0.3.0.0',
    'author': 'Golok Technology',
    'support': 'patelyash.gokul@gmail.com',
    'category': 'Manufacturing',
    'license': 'OPL-1',
    'price': 139.0,
    'currency': 'USD',
    'depends': ['mrp'],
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
    ],
    'application': True,
}



