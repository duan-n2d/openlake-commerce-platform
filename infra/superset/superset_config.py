import os

SECRET_KEY = os.getenv("SUPERSET_SECRET_KEY", "openlake-local-superset-development-key")
SQLALCHEMY_DATABASE_URI = "sqlite:////app/superset_home/superset.db"
FEATURE_FLAGS = {
    "ENABLE_TEMPLATE_PROCESSING": False,
    "DASHBOARD_RBAC": True,
}
WTF_CSRF_ENABLED = True
TALISMAN_ENABLED = False
