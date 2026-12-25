-- Все суммы храним в целых копейках, связи — по ID.
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    initial_balance INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
);
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('income', 'expense')),
    UNIQUE (name, kind)
);
CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY,
    date TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('income', 'expense', 'transfer')),
    amount INTEGER NOT NULL CHECK (amount > 0),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    category_id INTEGER REFERENCES categories(id),
    recipient_id INTEGER REFERENCES accounts(id),
    comment TEXT NOT NULL DEFAULT '',
    CHECK ((kind = 'transfer' AND category_id IS NULL AND recipient_id IS NOT NULL AND recipient_id <> account_id)
        OR (kind IN ('income', 'expense') AND category_id IS NOT NULL AND recipient_id IS NULL))
);
CREATE TABLE IF NOT EXISTS goals (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    target INTEGER NOT NULL CHECK (target > 0),
    saved INTEGER NOT NULL CHECK (saved >= 0),
    deadline TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
