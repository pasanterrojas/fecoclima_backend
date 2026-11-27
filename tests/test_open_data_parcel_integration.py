"""New optical provider remains visible through preview, promotion and history."""

from uuid import UUID

import pytest
from sqlalchemy import select
from test_parcel_imagery import imagery, integration_setup  # noqa: F401
from test_plot_integration import DATABASE, POLYGON, payload

from app.core.config import settings
from app.db.models import Plot, SatelliteObservation
from app.services import satellite
from app.services import satellite_open_data as open_data

pytestmark = pytest.mark.skipif(not DATABASE, reason="Requires disposable FECOCLIMA_TEST_DB_URL")


async def test_open_data_images_survive_preview_promotion(imagery, monkeypatch):  # noqa: F811
    db, user, crop, station, private, public = imagery
    monkeypatch.setattr(settings, "satellite_processing_backend", "OPEN_DATA")
    monkeypatch.setattr(settings, "satellite_open_data_max_side", 64)
    response = await public.post("/public/parcel-imagery", json={"geojson": POLYGON})
    plot = await db.get(Plot, UUID(response.json()["id"]))
    feature = {
        "id": "synthetic-open-scene",
        "collection": "sentinel-2-c1-l2a",
        "properties": {"datetime": "2026-11-25T10:00:00Z"},
        "assets": {},
    }

    async def catalog(*_args):
        return [feature]

    import numpy as np

    def band(_asset, _transform, width, height, *, categorical=False):
        return np.full((height, width), 4 if categorical else 0.4, dtype=np.float32)

    monkeypatch.setattr(open_data, "search_scenes", catalog)
    monkeypatch.setattr(open_data, "read_band", band)
    result = await satellite.sync_satellite_for_station(db, None, plot_id=plot.id)
    assert result["status"] == "PROCESSED"
    observation = await db.get(SatelliteObservation, UUID(result["observation_id"]))
    assert observation.provider == open_data.PROVIDER
    assert observation.raw_payload["processing_units_used"] == 0
    snapshot = (await public.get(f"/public/parcel-imagery/{plot.id}")).json()
    assert snapshot["history_count"] == 1
    image_url = snapshot["satellite"]["index_images"]["ndvi"]
    assert (await public.get(image_url)).status_code == 200
    assert (await private.post("/parcels", json=payload(crop.id))).json()["id"] == str(plot.id)
    history = (await private.get(f"/parcels/{plot.id}/satellite/history")).json()
    assert history["items"][0]["provider"] == open_data.PROVIDER
    assert history["items"][0]["processing_backend"] == "OPEN_DATA"
    assert (await private.get(history["items"][0]["index_images"]["ndvi"])).status_code == 200
    # Reusing the same acquisition updates the record instead of duplicating it.
    await satellite.sync_satellite_for_station(db, None, plot_id=plot.id, force=True)
    rows = (
        await db.scalars(
            select(SatelliteObservation).where(
                SatelliteObservation.plot_id == plot.id,
                SatelliteObservation.provider == open_data.PROVIDER,
            )
        )
    ).all()
    assert len(rows) == 1

    # A newer but cloudy stored scene must not replace the selected clear capture.
    from datetime import UTC, datetime
    from app.services.plot_satellite_context import plot_satellite_context
    partial = SatelliteObservation(plot_id=plot.id, provider=open_data.PROVIDER,
        captured_at=datetime(2026, 11, 26, 10, tzinfo=UTC), ndvi=0.2,
        raw_payload={**observation.raw_payload, 'coverage_selected_at': None,
                     'quality': {**observation.raw_payload['quality'], 'valid_coverage_percentage': 50}})
    db.add(partial)
    await db.commit()
    snapshot = (await public.get(f"/public/parcel-imagery/{plot.id}")).json()
    history = (await private.get(f"/parcels/{plot.id}/satellite/history")).json()
    assert history['items'][0]['id'] == str(observation.id)
    selected, _, _ = await plot_satellite_context(db, plot)
    assert selected['id'] == str(observation.id)
    explicit, _, _ = await plot_satellite_context(db, plot, observation_id=partial.id)
    assert explicit['id'] == str(partial.id)
