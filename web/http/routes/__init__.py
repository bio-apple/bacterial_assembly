"""HTTP route modules for the 分析工作台.

Pages and API are registered separately; endpoint names stay flat via a nameless blueprint.
"""

from __future__ import annotations

from flask import Blueprint

from web.http.routes.api import catalog as api_catalog
from web.http.routes.api import jobs as api_jobs
from web.http.routes.api import notices as api_notices
from web.http.routes.api import ops as api_ops
from web.http.routes.api import uploads as api_uploads
from web.http.routes.pages import accounts as pages_accounts
from web.http.routes.pages import catalog as pages_catalog
from web.http.routes.pages import jobs as pages_jobs


def register_blueprints(app) -> None:
    modules = (
        pages_catalog,
        pages_jobs,
        pages_accounts,
        api_uploads,
        api_jobs,
        api_catalog,
        api_notices,
        api_ops,
    )
    http_bp = Blueprint("http_handlers", __name__)
    for module in modules:
        bp = Blueprint(module.__name__.rsplit(".", 1)[-1], __name__)
        module.register_routes(bp)
        for deferred in bp.deferred_functions:
            http_bp.record(deferred)
    app.register_blueprint(http_bp, name="")
