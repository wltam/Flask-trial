"""Tests for the development seed helper.

The seed helper is not part of the application, so it is the only module
under test that lives next to it rather than inside the application package.
"""

from toms.seed import DEMO_USERS, seed_demo


def test_seed_demo_creates_one_account_per_role(app, db):
    created = seed_demo()
    assert len(created) == len(DEMO_USERS)

    rows = db.execute(
        'SELECT u.username, r.role_name FROM users AS u '
        'JOIN user_roles AS ur ON ur.user_id = u.user_id '
        'JOIN roles AS r ON r.role_id = ur.role_id'
    ).fetchall()
    assert len(rows) == len(DEMO_USERS)
    assert {row['role_name'] for row in rows} == {role for _, _, _, role in DEMO_USERS}


def test_seed_demo_can_be_run_twice(app, db):
    seed_demo()
    assert seed_demo() == []
    count = db.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    assert count == len(DEMO_USERS)


def test_the_demo_passwords_are_hashed(app, db):
    seed_demo()
    row = db.execute("SELECT password FROM users WHERE username='admin'").fetchone()
    assert row['password'] != 'admin123'
    assert row['password'].startswith('scrypt:')
