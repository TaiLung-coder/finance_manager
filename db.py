"""Подключение SQLite, расчёты и начальные данные."""
import sqlite3
from datetime import date
from pathlib import Path
from flask import current_app, g


def get_db():
    # Одно подключение на запрос. Именованные столбцы удобны в шаблонах.
    if 'db' not in g:
        g.db = sqlite3.connect(current_app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db


def close_db(error=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    get_db().executescript(Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))


def balances():
    """Операция-перевод содержит оба счёта в одной записи, поэтому неделима."""
    return get_db().execute('''
        SELECT a.*, a.initial_balance + COALESCE(SUM(CASE
            WHEN o.kind = 'income' AND o.account_id = a.id THEN o.amount
            WHEN o.kind = 'expense' AND o.account_id = a.id THEN -o.amount
            WHEN o.kind = 'transfer' AND o.account_id = a.id THEN -o.amount
            WHEN o.kind = 'transfer' AND o.recipient_id = a.id THEN o.amount
            ELSE 0 END), 0) AS balance
        FROM accounts a LEFT JOIN operations o
          ON o.account_id = a.id OR o.recipient_id = a.id
        GROUP BY a.id ORDER BY a.active DESC, a.id
    ''').fetchall()


def monthly_totals(month):
    result = get_db().execute('''SELECT kind, SUM(amount) AS total FROM operations
        WHERE substr(date, 1, 7) = ? AND kind IN ('income', 'expense') GROUP BY kind''', (month,)).fetchall()
    totals = {'income': 0, 'expense': 0}
    for row in result:
        totals[row['kind']] = row['total']
    return totals


def seed_demo(today):
    """Загрузить только в пустую БД, без удаления и повторных вставок."""
    db = get_db()
    # BEGIN IMMEDIATE не позволяет двум запускам одновременно наполнить БД.
    with db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM metadata WHERE key='demo_loaded'").fetchone():
            return 'Учебные данные уже были загружены. Дубликатов нет.'
        for table in ('accounts', 'categories', 'operations', 'goals'):
            # table — исключительно фиксированный внутренний список, не ввод пользователя.
            if db.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone():
                return 'База не пуста. Учебные данные не добавлены, ваши записи сохранены.'
        card = db.execute('INSERT INTO accounts(name, initial_balance) VALUES (?, ?)', ('Учебная карта', 1000000)).lastrowid
        cash = db.execute('INSERT INTO accounts(name, initial_balance) VALUES (?, ?)', ('Учебные наличные', 200000)).lastrowid
        ids = []
        for name, kind in [('Зарплата','income'), ('Подработка','income'), ('Продукты','expense'),
                           ('Транспорт','expense'), ('Связь','expense'), ('Развлечения','expense')]:
            ids.append(db.execute('INSERT INTO categories(name, kind) VALUES (?, ?)', (name, kind)).lastrowid)
        previous = date(today.year - (today.month == 1), 12 if today.month == 1 else today.month - 1, 1)
        current = today.replace(day=1)
        for month in (previous, current):
            examples = [('income', 5000000, card, ids[0], None), ('income', 350000, card, ids[1], None),
                        ('expense', 210000, card, ids[2], None), ('expense', 45000, cash, ids[3], None),
                        ('expense', 60000, card, ids[4], None), ('transfer', 300000, card, None, cash),
                        ('expense', 130000, cash, ids[2], None), ('expense', 150000, card, ids[5], None),
                        ('expense', 35000, cash, ids[3], None), ('transfer', 50000, cash, None, card)]
            for i, (kind, amount, account, category, recipient) in enumerate(examples, 1):
                day = min(i, today.day) if month == current else i
                db.execute('''INSERT INTO operations(date,kind,amount,account_id,category_id,recipient_id,comment)
                    VALUES (?,?,?,?,?,?,?)''', (month.replace(day=day).isoformat(),kind,amount,account,category,recipient,'Учебный пример'))
        deadline = date(today.year + 1, today.month, 1).isoformat()
        db.executemany('INSERT INTO goals(name,target,saved,deadline) VALUES (?,?,?,?)',
                       [('Учебная цель: ноутбук',10000000,2500000,deadline), ('Учебная цель: поездка',4000000,1000000,deadline)])
        db.execute("INSERT INTO metadata VALUES ('demo_loaded', '1')")
    return 'Добавлено: 2 счёта, 6 категорий, 20 операций за 2 месяца, 2 цели. Все данные вымышлены.'
