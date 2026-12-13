import pytest
from sqlalchemy.engine import make_url

from app.core.config import settings


@pytest.fixture(scope="module")
def disposable_bridge_databases():
    databases = [make_url(settings.DATABASE_URL), make_url(settings.ERP_DATABASE_URL)]
    if any(not (url.database or "").endswith("_test") for url in databases):
        pytest.skip("Use separate disposable DATABASE_URL and ERP_DATABASE_URL databases ending in _test")
    if databases[0].database == databases[1].database:
        pytest.fail("The control plane and ERP require distinct test databases")
