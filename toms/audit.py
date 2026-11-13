from flask import flash, g, render_template, request, session, redirect, url_for, Blueprint


from toms.db import get_db

bp = Blueprint('audit', __name__, url_prefix='/audit')

@bp.route('/history', methods=('GET', 'POST'))
def history():
    # For now, just render the audit history template
    return render_template('audit/audit.html')