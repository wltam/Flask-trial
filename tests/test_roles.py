"""Tests for the role helpers and the role_required decorator."""

from toms.roles import (
    ROLES,
    assign_role,
    count_admins,
    get_all_roles,
    get_all_user_roles,
    get_user_roles,
    has_admin,
)


def test_seed_roles_creates_every_known_role(db):
    names = [row['role_name'] for row in get_all_roles()]
    assert names == [name for name, _ in ROLES]


def test_new_user_has_no_role(db, make_user):
    user_id = make_user('plain')
    assert get_user_roles(user_id) == []


def test_assign_role_sets_the_role(db, make_user):
    user_id = make_user('worker')
    assert assign_role(user_id, 'iow') is True
    db.commit()
    assert get_user_roles(user_id) == ['iow']


def test_assign_role_replaces_the_previous_one(db, make_user):
    user_id = make_user('worker')
    assign_role(user_id, 'iow')
    assign_role(user_id, 'engineer')
    db.commit()
    assert get_user_roles(user_id) == ['engineer']


def test_get_all_user_roles_holds_everyone_in_one_go(db, make_user):
    first = make_user('one')
    second = make_user('two')
    assign_role(first, 'iow')
    assign_role(second, 'engineer')
    db.commit()

    roles = get_all_user_roles()
    assert roles[first] == ['iow']
    assert roles[second] == ['engineer']
    assert set(roles) == {first, second}


def test_assign_empty_role_removes_every_role(db, make_user):
    user_id = make_user('worker')
    assign_role(user_id, 'iow')
    assign_role(user_id, '')
    db.commit()
    assert get_user_roles(user_id) == []


def test_assign_unknown_role_is_refused(db, make_user):
    user_id = make_user('worker')
    assign_role(user_id, 'iow')
    assert assign_role(user_id, 'wizard') is False
    db.commit()
    assert get_user_roles(user_id) == ['iow']


def test_has_admin_and_count_admins(db, make_user):
    assert has_admin() is False
    assert count_admins() == 0

    make_user('boss', 'admin')
    assert has_admin() is True
    assert count_admins() == 1

    second = make_user('boss2', 'admin')
    assert count_admins() == 2
    assert count_admins(exclude_user_id=second) == 1


def test_inactive_admin_does_not_count(db, make_user):
    make_user('boss', 'admin')
    make_user('sleepy', 'admin', is_active=0)
    assert count_admins() == 1


def test_role_required_sends_anonymous_users_to_login(client):
    response = client.get('/admin/users')
    assert response.status_code == 302
    assert '/auth/login' in response.headers['Location']


def test_role_required_gives_403_to_the_wrong_role(client, make_user, login):
    make_user('worker', 'iow')
    login('worker', 'password123')
    assert client.get('/admin/users').status_code == 403


def test_role_required_lets_the_right_role_in(client, make_user, login):
    make_user('boss', 'admin')
    login('boss', 'password123')
    assert client.get('/admin/users').status_code == 200
