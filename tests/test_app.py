"""Приёмочные тесты. Каждый тест использует отдельную временную БД."""
import tempfile
import unittest
from pathlib import Path
from datetime import date
from app import create_app, today, percentage
from db import get_db, balances, monthly_totals, seed_demo


class FinanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = {'TESTING': True, 'DATABASE': str(Path(self.temp.name) / 'test.sqlite3'), 'SECRET_KEY': 'test-only-key'}
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.token = session['csrf_token']
        self.date = today().isoformat()

    def tearDown(self):
        self.temp.cleanup()

    def post(self, url, **data):
        return self.client.post(url, data={'csrf_token': self.token, **data})

    def setup_reference(self):
        self.assertEqual(self.post('/accounts/add', name='Карта', initial_balance='10000').status_code, 302)
        self.assertEqual(self.post('/accounts/add', name='Наличные', initial_balance='0').status_code, 302)
        self.assertEqual(self.post('/categories/add', name='Зарплата', kind='income').status_code, 302)
        self.assertEqual(self.post('/categories/add', name='Продукты', kind='expense').status_code, 302)

    def operation(self, kind, amount, account='1', category='', recipient='', path='/operations/add', **extra):
        data = dict(date=self.date, kind=kind, amount=amount, account_id=account,
                    category_id=category, recipient_id=recipient, comment='')
        data.update(extra)
        return self.post(path, **data)

    def balance_values(self):
        with self.app.app_context():
            return {a['id']: a['balance'] for a in balances()}

    def rows(self, table):
        with self.app.app_context():
            return get_db().execute(f'SELECT * FROM {table}').fetchall()

    def test_income_expense_transfer_delete_and_goal(self):
        self.setup_reference()
        self.assertEqual(self.operation('income', '5000', category='1').status_code, 302)
        self.assertEqual(self.operation('expense','2000',category='2').status_code,302)
        self.assertEqual(self.balance_values()[1], 1300000)
        self.assertEqual(self.operation('transfer','3000',recipient='2').status_code,302)
        self.assertEqual(self.balance_values(), {1:1000000,2:300000})
        with self.app.app_context():
            self.assertEqual(monthly_totals(self.date[:7]), {'income':500000,'expense':200000})
        self.assertEqual(self.post('/operations/2/delete').status_code,302)
        self.assertEqual(self.balance_values(),{1:1200000,2:300000})
        self.assertEqual(self.post('/goals',name='Цель',target='10000',saved='2500',deadline=self.date).status_code,302)
        self.assertEqual(percentage(250000,1000000),25)
        self.assertIn('25,00%', self.client.get('/goals').get_data(as_text=True))
        self.assertEqual(self.balance_values(),{1:1200000,2:300000})

    def test_invalid_inputs_leave_data_unchanged(self):
        self.setup_reference()
        for args in [dict(kind='transfer',amount='3000',recipient='1'),
                     dict(kind='income',amount='10',category='2'),
                     dict(kind='expense',amount='0',category='2'),
                     dict(kind='expense',amount='-1',category='2'),
                     dict(kind='expense',amount='1.001',category='2'),
                     dict(kind='expense',amount='NaN',category='2'),
                     dict(kind='expense',amount='10',category='2',date='2026-02-30'),
                     dict(kind='expense',amount='10',category='2',account='999'),
                     dict(kind='transfer',amount='10',recipient='999'),
                     dict(kind='invalid',amount='10',category='2')]:
            with self.subTest(args=args):
                self.assertEqual(self.operation(**args).status_code,400)
        self.assertEqual(len(self.rows('operations')),0)
        self.assertEqual(self.balance_values(),{1:1000000,2:0})
        self.assertEqual(self.post('/goals',name='Цель',target='0',saved='0',deadline=self.date).status_code,400)
        self.assertEqual(len(self.rows('goals')),0)

    def test_edit_operation_and_exact_cents(self):
        self.setup_reference()
        self.assertEqual(self.operation('expense','0,10',category='2').status_code,302)
        self.assertEqual(self.operation('expense','0.20',category='2').status_code,302)
        self.assertEqual(self.balance_values()[1],999970)
        self.assertEqual(self.operation('transfer','3.25',recipient='2',path='/operations/1/edit').status_code,302)
        self.assertEqual(self.balance_values(),{1:999655,2:325})
        self.assertEqual(self.operation('transfer','5',recipient='1',path='/operations/1/edit').status_code,400)
        self.assertEqual(self.balance_values(),{1:999655,2:325})

    def test_archiving_negative_balance_and_new_operations(self):
        self.setup_reference()
        self.operation('transfer','11000',recipient='2')
        self.assertEqual(self.balance_values(),{1:-100000,2:1100000})
        self.assertIn('negative',self.client.get('/').get_data(as_text=True))
        self.assertEqual(self.post('/accounts/2/archive').status_code,302)
        self.assertEqual(self.rows('accounts')[1]['active'],0)
        self.assertEqual(self.operation('transfer','1',recipient='2').status_code,400)
        self.assertEqual(self.operation('transfer','10000',recipient='2',path='/operations/1/edit').status_code,302)
        self.assertEqual(len(self.rows('operations')),1)
        self.assertEqual(self.post('/accounts/add',name='Пустой',initial_balance='0').status_code,302)
        self.assertEqual(self.post('/accounts/3/archive').status_code,302)
        self.assertEqual(len(self.rows('accounts')),2)

    def test_filters_inclusive_and_recipient(self):
        self.setup_reference()
        self.operation('income','5000',category='1',date='2026-01-01',comment='INCOME_MARK')
        self.operation('expense','2000',category='2',date='2026-01-31',comment='EXPENSE_MARK')
        self.operation('transfer','3000',recipient='2',date='2026-02-01',comment='TRANSFER_MARK')
        html=self.client.get('/operations?date_from=2026-01-01&date_to=2026-01-31').get_data(as_text=True)
        self.assertIn('INCOME_MARK',html); self.assertIn('EXPENSE_MARK',html); self.assertNotIn('TRANSFER_MARK',html)
        html=self.client.get('/operations?account_id=2').get_data(as_text=True)
        self.assertIn('TRANSFER_MARK',html); self.assertNotIn('EXPENSE_MARK',html)
        html=self.client.get('/operations?category_id=2').get_data(as_text=True)
        self.assertIn('EXPENSE_MARK',html); self.assertNotIn('INCOME_MARK',html)
        self.assertEqual(self.client.get('/operations?date_from=2026-03-01&date_to=2026-02-01').status_code,400)

    def test_persistence_restart(self):
        self.setup_reference()
        self.operation('income','5.50',category='1')
        app2 = create_app(self.config)
        with app2.app_context():
            self.assertEqual(balances()[0]['balance'],1000550)
            self.assertEqual(len(get_db().execute('SELECT * FROM operations').fetchall()),1)

    def test_demo_idempotent(self):
        with self.app.app_context():
            seed_demo(date(2026,1,1))
            seed_demo(date(2026,1,1))
            for table, expected in [('accounts',2),('categories',6),('operations',20),('goals',2)]:
                self.assertEqual(get_db().execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0],expected)
            self.assertEqual(get_db().execute('SELECT COUNT(DISTINCT substr(date,1,7)) FROM operations').fetchone()[0],2)
        self.assertEqual(self.client.get('/').status_code,200)
        for page in ['/accounts','/operations','/operations/1/edit','/goals','/goals/1/edit']:
            self.assertEqual(self.client.get(page).status_code,200)

    def test_demo_does_not_overwrite_data(self):
        self.setup_reference()
        with self.app.app_context():
            seed_demo(today())
        self.assertEqual(len(self.rows('accounts')),2)
        self.assertEqual(len(self.rows('operations')),0)

    def test_csrf_and_html_escaping(self):
        self.assertEqual(self.client.post('/accounts/add',data={'name':'Bad','initial_balance':'0'}).status_code,400)
        self.assertEqual(self.client.post('/accounts/add',data={'csrf_token':'☃','name':'Bad','initial_balance':'0'}).status_code,400)
        self.assertEqual(len(self.rows('accounts')),0)
        self.post('/accounts/add',name='<script>alert(1)</script>',initial_balance='0')
        html = self.client.get('/accounts').get_data(as_text=True)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<script>alert(1)</script>',html)

    def test_goal_edit_and_zero_division(self):
        self.setup_reference()
        self.post('/goals',name='Цель',target='10000',saved='2500',deadline=self.date)
        self.assertEqual(self.post('/goals/1/edit',name='Цель',target='10000',saved='5000',deadline=self.date).status_code,302)
        self.assertIn('50,00%',self.client.get('/goals').get_data(as_text=True))
        self.assertEqual(self.balance_values()[1],1000000)
        self.assertEqual(percentage(0,0),0)


if __name__ == '__main__':
    unittest.main()
