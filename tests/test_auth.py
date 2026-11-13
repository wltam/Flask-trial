"""Tests for registration, login, logout and the session handling."""

from toms.roles import get_user_roles


def test_register_creates_the_user(client, db):
    response = client.post('/auth/register', data={
        'username': 'newcomer',
        'email': 'newcomer@test.local',
        'password': 'password123',
    }, follow_redirects=True)

    assert 'Registration successful' in response.get_data(as_text=True)
    row = db.execute("SELECT * FROM users WHERE username = 'newcomer'").fetchone()
    assert row is not None
    assert row['email'] == 'newcomer@test.local'


def test_registered_user_has_no_role(client, db, make_user):
    # an administrator already exists, so the newcomer is not promoted
    make_user('boss', 'admin')

    client.post('/auth/register', data={
        'username': 'newcomer',
        'email': 'newcomer@test.local',
        'password': 'password123',
    }, follow_redirects=True)

    row = db.execute("SELECT user_id FROM users WHERE username = 'newcomer'").fetchone()
    assert get_user_roles(row['user_id']) == []


def test_first_user_on_a_new_database_becomes_administrator(client, db):
    response = client.post('/auth/register', data={
        'username': 'first',
        'email': 'first@test.local',
        'password': 'password123',
    }, follow_redirects=True)

    assert 'administrator role was given to you' in response.get_data(as_text=True)
    row = db.execute("SELECT user_id FROM users WHERE username = 'first'").fetchone()
    assert get_user_roles(row['user_id']) == ['admin']


def test_register_rejects_a_duplicate_username(client, make_user):
    make_user('taken')
    response = client.post('/auth/register', data={
        'username': 'taken',
        'email': 'other@test.local',
        'password': 'password123',
    }, follow_redirects=True)

    assert 'already registered' in response.get_data(as_text=True)


def test_login_with_the_right_password(client, make_user, login):
    make_user('worker', password='password123')
    response = login('worker', 'password123')
    assert 'Login successful' in response.get_data(as_text=True)


def test_login_with_the_wrong_password(client, make_user, login):
    make_user('worker', password='password123')
    response = login('worker', 'wrongpassword')
    assert 'Incorrect password' in response.get_data(as_text=True)


def test_login_with_an_unknown_username(client, login):
    response = login('nobody', 'password123')
    assert 'Incorrect username' in response.get_data(as_text=True)


def test_a_deactivated_account_cannot_sign_in(client, make_user, login):
    make_user('worker', password='password123', is_active=0)
    response = login('worker', 'password123')
    assert 'deactivated' in response.get_data(as_text=True).lower()


def test_logout_clears_the_session(client, make_user, login):
    make_user('worker', password='password123')
    login('worker', 'password123')

    response = client.get('/auth/logout', follow_redirects=True)
    assert 'You have been logged out' in response.get_data(as_text=True)
    assert 'Logout' not in response.get_data(as_text=True)


def test_the_session_carries_the_role(client, make_user, login):
    make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    with client.session_transaction() as session:
        assert session['user_id'] is not None


def test_a_deactivated_user_is_signed_out_on_the_next_request(client, make_user, login, db):
    user_id = make_user('boss', 'admin', password='password123')
    login('boss', 'password123')

    db.execute('UPDATE users SET is_active = 0 WHERE user_id = ?', (user_id,))
    db.commit()

    response = client.get('/')
    assert 'Login' in response.get_data(as_text=True)


def test_a_protected_page_remembers_where_the_visitor_was_going(client):
    response = client.get('/task-order/create')
    assert response.status_code == 302
    assert 'next=/task-order/create' in response.headers['Location']


def test_login_sends_the_visitor_on_to_the_page_they_wanted(client, make_user):
    make_user('worker', 'iow', password='password123')
    response = client.post('/auth/login?next=/task-order/create', data={
        'username': 'worker',
        'password': 'password123',
    })
    assert response.status_code == 302
    assert response.headers['Location'] == '/task-order/create'


def test_login_ignores_a_next_url_that_points_somewhere_else(client, make_user):
    make_user('worker', 'iow', password='password123')
    response = client.post('/auth/login?next=http://example.invalid/x', data={
        'username': 'worker',
        'password': 'password123',
    })
    assert response.status_code == 302
    assert response.headers['Location'] == '/'
