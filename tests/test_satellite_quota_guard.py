"""Free mode must never reach quota-consuming HTTP calls."""
from datetime import UTC, datetime

import pytest

from app.core.config import settings
from app.services import satellite, plot_satellite


@pytest.mark.asyncio
async def test_free_mode_blocks_all_processing_before_authentication(monkeypatch):
    monkeypatch.setattr(settings, 'satellite_processing_backend', 'OPEN_DATA')
    async def forbidden(*args, **kwargs):
        pytest.fail('Free mode attempted to authenticate for image processing')
    monkeypatch.setattr(satellite, '_access_token', forbidden)
    monkeypatch.setattr(plot_satellite, '_access_token', forbidden)
    now = datetime.now(UTC)
    calls = [
        satellite._process_raster({}, now, now, 100, None, evalscript='', media_type='image/png'),
        satellite._index_statistics({}, now, 100, None),
        plot_satellite._raster({}, now, radar=False, integration=None),
        plot_satellite._raster({}, now, radar=True, integration=None),
    ]
    for call in calls:
        with pytest.raises(RuntimeError, match='OPEN_DATA bloquea'):
            await call


@pytest.mark.asyncio
async def test_admin_test_authenticates_without_processing_or_catalog(monkeypatch):
    async def integration(db):
        return None
    async def token(*args):
        return 'test-token'
    async def forbidden(*args, **kwargs):
        pytest.fail('Administrative test attempted image processing or catalog lookup')
    monkeypatch.setattr(satellite, '_integration', integration)
    monkeypatch.setattr(satellite, '_oauth_credentials', lambda _: ('client', 'secret'))
    monkeypatch.setattr(satellite, '_access_token', token)
    for name in ['_process_raster', '_index_statistics', '_search_copernicus_catalog_for_geometry']:
        monkeypatch.setattr(satellite, name, forbidden)
    result = await satellite.test_copernicus_integration(None)
    assert result['status'] == 'AUTHENTICATED'
    assert result['processing_units_used'] == 0
    assert result['image_available'] is False
