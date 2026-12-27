"""
Look at a database before and after a release, without changing it.

    python release_check.py "postgresql://..."

Run it on its own, not through `flask`: starting the app would run the new migrations first.
It works on the old and the new tables, so the totals can be compared.
"""

import sys

from sqlalchemy import create_engine, text

COUNTED_TABLES = (
    'users', 'camps', 'camp_workers', 'churches', 'registrations', 'payments',
    'financial_transactions', 'pledges', 'purchases', 'rooms', 'room_allocations',
)
MONEY_TABLES = ('payments', 'financial_transactions', 'pledges', 'purchases')

MANAGERS = """
    SELECT DISTINCT full_name, email FROM users
    JOIN camp_workers ON camp_workers.user_id = users.id
    WHERE users.role = 'camp_manager' ORDER BY full_name
"""
WITHOUT_A_CAMP = """
    SELECT full_name, email FROM users
    WHERE id NOT IN (SELECT user_id FROM camp_workers) ORDER BY full_name
"""
COUNTED_TWICE = """
    SELECT camps.name, COUNT(*), SUM(financial_transactions.amount) FROM financial_transactions
    JOIN camps ON camps.id = financial_transactions.camp_id
    WHERE financial_transactions.description LIKE 'Overflow of Camp payment for ref %'
      AND NOT financial_transactions.is_deleted
    GROUP BY camps.name ORDER BY camps.name
"""


def report(connection):
    """The whole check as lines of text."""
    def rows(sql):
        return connection.execute(text(sql)).all()

    yield 'Totals'
    for table in COUNTED_TABLES:
        yield f"  {table}: {rows(f'SELECT COUNT(*) FROM {table}')[0][0]}"
    for table in MONEY_TABLES:
        yield f"  {table} amount: {rows(f'SELECT COALESCE(SUM(amount), 0) FROM {table}')[0][0]}"
    yield 'Managers. Each will manage every camp in the organisation; check that you know them all'
    yield from _people(rows(MANAGERS))
    yield 'Accounts in no camp. They will not be able to open anything'
    yield from _people(rows(WITHOUT_A_CAMP))
    yield 'Overpayments that may be counted twice'
    for camp, count, amount in rows(COUNTED_TWICE):
        yield f'  {camp}: {count} entries, {amount:.2f}'


def _people(rows):
    return [f'  {name} <{email}>' for name, email in rows] or ['  none']


def main(database_url):
    engine = create_engine(database_url)
    with engine.connect() as connection:
        if engine.dialect.name == 'postgresql':
            connection.execute(text('SET TRANSACTION READ ONLY'))
        for line in report(connection):
            print(line)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
