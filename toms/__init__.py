import os
from flask import Flask, render_template, url_for


app = Flask(__name__, instance_relative_config=True)

# Load the default configuration
app.config.from_mapping(
    SECRET_KEY='dev',
    DATABASE=os.path.join(app.instance_path, 'toms.sqlite'),
)

# Ensure the instance folder exists
os.makedirs(app.instance_path, exist_ok=True)

# Load the configuration from the config.py file if it exists
from . import db
db.init_app(app)

# Register for routing
@app.route('/test')
def test():
    return render_template('testing.html')

@app.route('/')
def home():
    return render_template('home.html')


# Error pages. Flask does not pick up 403.html / 404.html on its own,
# the handler has to be registered.
@app.errorhandler(403)
def forbidden(error):
    return render_template('403.html'), 403

@app.errorhandler(404)
def not_found(error):
    return render_template('404.html'), 404


# Register the blueprint
from . import auth
app.register_blueprint(auth.bp)

from . import audit
app.register_blueprint(audit.bp)

from . import admin
app.register_blueprint(admin.bp)

from . import task_order
app.register_blueprint(task_order.bp)

# Development helper, not part of the application
from . import seed
seed.init_app(app)