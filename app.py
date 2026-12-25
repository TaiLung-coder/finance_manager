"""Персональный финансовый менеджер. Маршруты Flask и проверки форм."""
import hmac
import os
import re
import secrets
import sqlite3
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from db import get_db, close_db, init_db, balances, monthly_totals, seed_demo

KINDS = {'income': 'Доход', 'expense': 'Расход', 'transfer': 'Перевод'}


def today():
    return datetime.now(ZoneInfo('Europe/Moscow')).date()


def money(value):
    return f'{Decimal(value) / 100:,.2f}'.replace(',', ' ').replace('.', ',') + ' ₽'


def percentage(saved, target):
    return Decimal(saved) * 100 / Decimal(target) if target else Decimal(0)


def parse_money(form, key, errors, minimum=None):
    """Строка → копейки без float; лишние знаки после запятой не округляем."""
    value = form.get(key, '').strip().replace(',', '.')
    if not re.fullmatch(r'-?[0-9]{1,12}(\.[0-9]{1,2})?', value):
        errors[key] = 'Введите сумму (до 2 знаков после запятой, максимум 12 цифр до неё).'
        return 0
    cents = int(Decimal(value) * 100)
    if minimum is not None and cents < minimum:
        errors[key] = 'Сумма должна быть больше нуля.' if minimum == 1 else 'Сумма не может быть отрицательной.'
    return cents


def parse_date(form, key, errors):
    value = form.get(key, '')
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError:
        errors[key] = 'Укажите корректную дату.'
    return value


def parse_name(form, key, errors):
    value = form.get(key, '').strip()
    if not 1 <= len(value) <= 100:
        errors[key] = 'Введите название длиной от 1 до 100 символов.'
    return value


def parse_id(form, key, errors, table, required=True):
    raw = form.get(key, '')
    if not raw and not required:
        return None
    if not re.fullmatch(r'[0-9]{1,18}', raw):
        errors[key] = 'Выберите значение из списка.'
        return None
    # table передаётся только из нашего кода (accounts или categories).
    row = get_db().execute(f'SELECT * FROM {table} WHERE id = ?', (int(raw),)).fetchone()
    if row is None:
        errors[key] = 'Объект не найден.'
    return row


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    Path(app.instance_path).mkdir(exist_ok=True)
    # Можно задать SECRET_KEY в окружении. Иначе используется временный случайный ключ.
    app.config.from_mapping(DATABASE=str(Path(app.instance_path) / 'finance.sqlite3'),
                            SECRET_KEY=os.environ.get('SECRET_KEY') or secrets.token_hex(32),
                            SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax')
    if config:
        app.config.update(config)
    app.teardown_appcontext(close_db)
    app.jinja_env.filters['money'] = money
    app.jinja_env.globals['percentage'] = percentage

    @app.context_processor
    def common():
        if 'csrf_token' not in session:
            session['csrf_token'] = secrets.token_hex(32)
        return {'csrf_token': session['csrf_token'], 'kinds': KINDS, 'today': today().isoformat()}

    @app.before_request
    def check_csrf():
        # Любой изменяющий запрос требует секретный токен из текущей сессии.
        if request.method == 'POST':
            token = session.get('csrf_token', '')
            submitted = request.form.get('csrf_token', '')
            if not token or not hmac.compare_digest(token.encode(), submitted.encode()):
                abort(400, description='Защитный код формы устарел. Откройте страницу заново.')

    @app.errorhandler(400)
    @app.errorhandler(404)
    def error_page(error):
        return render_template('error.html', message=error.description), error.code

    @app.get('/')
    def overview():
        accounts = balances()
        totals = monthly_totals(today().strftime('%Y-%m'))
        return render_template('overview.html', accounts=accounts, totals=totals,
                               total=sum(a['balance'] for a in accounts), month=today().strftime('%m.%Y'))

    def account_page(errors=None, form=None, section='account', status=200):
        return render_template('accounts.html', accounts=balances(), categories=get_db().execute(
            'SELECT * FROM categories ORDER BY kind, name').fetchall(), errors=errors or {},
            form=form or {}, section=section), status

    @app.get('/accounts')
    def accounts_page():
        return account_page()

    @app.post('/accounts/add')
    def add_account():
        errors = {}
        form = request.form
        name = parse_name(form, 'name', errors)
        initial = parse_money(form, 'initial_balance', errors)
        if not errors:
            try:
                with get_db() as db:
                    db.execute('INSERT INTO accounts(name, initial_balance) VALUES (?, ?)', (name, initial))
            except sqlite3.IntegrityError:
                errors['name'] = 'Счёт с таким названием уже существует.'
        if errors:
            return account_page(errors, form, status=400)
        flash('Счёт создан.')
        return redirect(url_for('accounts_page'))

    @app.post('/accounts/<int:account_id>/archive')
    def archive_account(account_id):
        db = get_db()
        with db:
            row = db.execute('SELECT * FROM accounts WHERE id = ?', (account_id,)).fetchone()
            if row is None:
                abort(404)
            # Не удаляем историю: счёт с операциями только архивируем.
            used = db.execute('SELECT 1 FROM operations WHERE account_id=? OR recipient_id=?', (account_id, account_id)).fetchone()
            if used:
                db.execute('UPDATE accounts SET active=0 WHERE id=?', (account_id,))
                flash('Счёт архивирован. История и остаток сохранены.')
            else:
                db.execute('DELETE FROM accounts WHERE id=?', (account_id,))
                flash('Счёт без операций удалён.')
        return redirect(url_for('accounts_page'))

    @app.post('/categories/add')
    def add_category():
        errors = {}
        form = request.form
        name = parse_name(form, 'name', errors)
        kind = form.get('kind', '')
        if kind not in ('income', 'expense'):
            errors['kind'] = 'Выберите доход или расход.'
        if not errors:
            try:
                with get_db() as db:
                    db.execute('INSERT INTO categories(name,kind) VALUES (?,?)', (name,kind))
            except sqlite3.IntegrityError:
                errors['name'] = 'Такая категория уже существует.'
        if errors:
            return account_page(errors, form, 'category', 400)
        flash('Категория создана.')
        return redirect(url_for('accounts_page'))

    @app.get('/operations')
    def operations_page():
        db = get_db()
        filters = request.args
        errors = {}
        conditions = []
        params = []
        for field, operator in [('date_from', '>='), ('date_to', '<=')]:
            if filters.get(field):
                value = parse_date(filters, field, errors)
                conditions.append(f'o.date {operator} ?')
                params.append(value)
        if filters.get('date_from') and filters.get('date_to') and filters['date_from'] > filters['date_to']:
            errors['date_to'] = 'Конец периода не может быть раньше начала.'
        if filters.get('account_id'):
            account = parse_id(filters, 'account_id', errors, 'accounts')
            if account:
                conditions.append('(o.account_id = ? OR o.recipient_id = ?)')
                params.extend([account['id'], account['id']])
        if filters.get('category_id'):
            category = parse_id(filters, 'category_id', errors, 'categories')
            if category:
                conditions.append('o.category_id = ?')
                params.append(category['id'])
        sql = '''SELECT o.*, a.name AS account, c.name AS category, r.name AS recipient
                 FROM operations o JOIN accounts a ON o.account_id=a.id
                 LEFT JOIN categories c ON o.category_id=c.id
                 LEFT JOIN accounts r ON o.recipient_id=r.id'''
        if conditions:
            sql += ' WHERE ' + ' AND '.join(conditions)
        rows = [] if errors else db.execute(sql + ' ORDER BY o.date DESC, o.id DESC', params).fetchall()
        return render_template('operations.html', operations=rows, accounts=balances(),
                               categories=db.execute('SELECT * FROM categories ORDER BY name').fetchall(),
                               filters=filters, errors=errors), 400 if errors else 200

    @app.route('/operations/add', methods=['GET', 'POST'])
    @app.route('/operations/<int:operation_id>/edit', methods=['GET', 'POST'])
    def operation_form(operation_id=None):
        db = get_db()
        old = None
        if operation_id is not None:
            old = db.execute('SELECT * FROM operations WHERE id=?', (operation_id,)).fetchone()
            if old is None:
                abort(404)
        form = dict(old) if old else {'date': today().isoformat(), 'kind': 'expense'}
        if old:
            form['amount'] = str(Decimal(old['amount']) / 100)
        errors = {}
        if request.method == 'POST':
            form = request.form
            kind = form.get('kind', '')
            if kind not in KINDS:
                errors['kind'] = 'Выберите тип операции.'
            operation_date = parse_date(form, 'date', errors)
            amount = parse_money(form, 'amount', errors, 1)
            account = parse_id(form, 'account_id', errors, 'accounts')
            category = None
            recipient = None
            if kind == 'transfer':
                recipient = parse_id(form, 'recipient_id', errors, 'accounts')
                if account and recipient and account['id'] == recipient['id']:
                    errors['recipient_id'] = 'Нельзя переводить деньги на тот же счёт.'
            elif kind in ('income', 'expense'):
                category = parse_id(form, 'category_id', errors, 'categories')
                if category and category['kind'] != kind:
                    errors['category_id'] = 'Тип категории должен совпадать с типом операции.'
            for field, row in [('account_id', account), ('recipient_id', recipient)]:
                # Архивные счета нельзя выбирать для новых операций, но старые записи доступны.
                if row and not row['active'] and (not old or old[field] != row['id']):
                    errors[field] = 'Счёт архивирован. Выберите активный счёт.'
            comment = form.get('comment', '').strip()
            if len(comment) > 500:
                errors['comment'] = 'Не более 500 символов.'
            if not errors:
                values = (operation_date, kind, amount, account['id'], category['id'] if category else None,
                          recipient['id'] if recipient else None, comment)
                # Один INSERT/UPDATE хранит весь перевод; with фиксирует или откатывает транзакцию.
                with db:
                    if old:
                        db.execute('''UPDATE operations SET date=?,kind=?,amount=?,account_id=?,category_id=?,
                                    recipient_id=?,comment=? WHERE id=?''', values + (operation_id,))
                    else:
                        db.execute('''INSERT INTO operations(date,kind,amount,account_id,category_id,recipient_id,comment)
                                    VALUES (?,?,?,?,?,?,?)''', values)
                flash('Операция сохранена.')
                return redirect(url_for('operations_page'))
        return render_template('operation_form.html', form=form, errors=errors, old=old,
                               accounts=balances(), categories=db.execute('SELECT * FROM categories ORDER BY name').fetchall()), 400 if errors else 200

    @app.post('/operations/<int:operation_id>/delete')
    def delete_operation(operation_id):
        with get_db() as db:
            cursor = db.execute('DELETE FROM operations WHERE id=?', (operation_id,))
            if cursor.rowcount == 0:
                abort(404)
        flash('Операция удалена. Остатки пересчитаны.')
        return redirect(url_for('operations_page'))

    @app.route('/goals', methods=['GET', 'POST'])
    @app.route('/goals/<int:goal_id>/edit', methods=['GET', 'POST'])
    def goals_page(goal_id=None):
        db = get_db()
        old = None
        if goal_id is not None:
            old = db.execute('SELECT * FROM goals WHERE id=?', (goal_id,)).fetchone()
            if old is None:
                abort(404)
        form = dict(old) if old else {'saved': '0'}
        if old:
            for key in ('target', 'saved'):
                form[key] = str(Decimal(old[key]) / 100)
        errors = {}
        if request.method == 'POST':
            form = request.form
            name = parse_name(form, 'name', errors)
            target = parse_money(form, 'target', errors, 1)
            saved = parse_money(form, 'saved', errors, 0)
            deadline = parse_date(form, 'deadline', errors)
            if not errors:
                with db:
                    if old:
                        db.execute('UPDATE goals SET name=?,target=?,saved=?,deadline=? WHERE id=?', (name,target,saved,deadline,goal_id))
                    else:
                        db.execute('INSERT INTO goals(name,target,saved,deadline) VALUES (?,?,?,?)', (name,target,saved,deadline))
                flash('Цель сохранена.')
                return redirect(url_for('goals_page'))
        return render_template('goals.html', goals=db.execute('SELECT * FROM goals ORDER BY deadline,id').fetchall(),
                               old=old, form=form, errors=errors), 400 if errors else 200

    @app.cli.command('seed-demo')
    def seed_demo_command():
        print(seed_demo(today()))

    with app.app_context():
        init_db()
    return app


app = create_app()

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=False)
