"""Shared pytest fixtures.

The test suite lives outside the application package and is never imported
by the application itself.
"""

import os
import sys
import tempfile

import pytest
from werkzeug.security import generate_password_hash

# make the project importable when pytest is run from the project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from toms import app as toms_app  # noqa: E402
from toms.db import get_db, init_db  # noqa: E402
from toms.roles import seed_roles  # noqa: E402
from toms.workflow import seed_thresholds  # noqa: E402


@pytest.fixture
def app():
    """The application, bound to a throw-away database."""
    original_database = toms_app.config['DATABASE']
    toms_app.config['TESTING'] = True
    toms_app.config['DATABASE'] = os.path.join(tempfile.mkdtemp(), 'test.sqlite')

    with toms_app.app_context():
        init_db()
        seed_roles()
        seed_thresholds()
        get_db().commit()

    yield toms_app

    toms_app.config['DATABASE'] = original_database


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def db(app):
    with app.app_context():
        yield get_db()


@pytest.fixture
def make_user(db):
    """Return a function that creates a user, optionally with a role."""
    def _make_user(username, role_name=None, password='password123',
                   email=None, is_active=1):
        cur = db.execute(
            'INSERT INTO users (username, password, email, is_active) '
            'VALUES (?, ?, ?, ?)',
            (username, generate_password_hash(password),
             email or f'{username}@test.local', is_active),
        )
        if role_name:
            role = db.execute(
                'SELECT role_id FROM roles WHERE role_name = ?', (role_name,)
            ).fetchone()
            db.execute(
                'INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)',
                (cur.lastrowid, role['role_id']),
            )
        db.commit()
        return cur.lastrowid
    return _make_user


@pytest.fixture
def login(client):
    """Return a function that signs a user in."""
    def _login(username, password):
        return client.post(
            '/auth/login',
            data={'username': username, 'password': password},
            follow_redirects=True,
        )
    return _login
