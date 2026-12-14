import sqlite3

import click
from flask import current_app, g


#connection to the database
def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(
            current_app.config['DATABASE'],)
        g.db.row_factory = sqlite3.Row
        # SQLite ignores foreign keys unless this is switched on
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db

def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


# for the first time initialize database
def init_db():
    db = get_db()
    with current_app.open_resource('schema.sql') as f:
        db.executescript(f.read().decode('utf8'))


@click.command('init-db')
def init_db_command():
    """Clear the existing data and create new tables."""
    init_db()

    # imported here because the seeders need this module, and importing
    # them at the top of the file would be a circle
    from toms.roles import seed_roles
    from toms.workflow import seed_thresholds

    seed_roles()
    seed_thresholds()
    get_db().commit()
    click.echo('Initialized the database.')


#initialize the database with the app
def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
