"""Spatial neighborhoods and stage evidence must agree before offering directions."""
from copy import deepcopy

import numpy as np
import pytest

from app.services.plot_satellite import spectral_review_candidates
from app.services.parcel_guidance import field_review_candidate
from test_parcel_guidance_locations import context


def test_isolated_low_pixel_does_not_create_a_region():
    data = context()
    values = np.full((7, 7), 0.8)
    values[3, 3] = 0.1
    assert spectral_review_candidates({'ndvi': values}, data['plot']['geojson']) == []
    values[2:5, 2:5] = 0.1
    points = spectral_review_candidates({'ndvi': values}, data['plot']['geojson'])
    assert len(points) == 1
    assert points[0]['minimum_neighbor_pixels'] == 9
    assert points[0]['value'] == 0.1
    values[3, 3] = np.nan
    assert spectral_review_candidates({'ndvi': values}, data['plot']['geojson']) == []


def evidence():
    data = context()
    values = np.full((7, 7), 0.1)
    data['inspection_point']['spectral_candidates'] = spectral_review_candidates({'savi': values}, data['plot']['geojson'])
    data['satellite']['analysis']['signals'] = []  # Generic NDVI can remain healthy.
    data['soy_satellite_criteria'] = {
        'actionable': True, 'evaluations': [{'index': 'savi', 'status': 'REFERENCE_RANGE',
        'attention_below': 0.3, 'field_checks': ['Contar plantas y revisar raíces.']}]}
    return data


def test_local_signal_is_not_hidden_by_healthy_parcel_average():
    candidate = field_review_candidate(evidence())
    assert candidate['spectral_neighborhood'] is True
    assert candidate['field_checks'] == ['Contar plantas y revisar raíces.']
    assert 'google.com/maps' in candidate['maps_url']


@pytest.mark.parametrize('change', ['unverified_criterion', 'wrong_index', 'clouds', 'outside', 'too_few_pixels', 'above_threshold'])
def test_neighborhood_requires_stage_quality_and_spatial_checks(change):
    data = deepcopy(evidence())
    point = data['inspection_point']['spectral_candidates'][0]
    if change == 'unverified_criterion': data['soy_satellite_criteria']['actionable'] = False
    if change == 'wrong_index': point['index'] = 'ndre'
    if change == 'clouds': data['satellite']['cloud_percentage'] = 80
    if change == 'outside': point['longitude'] = -56
    if change == 'too_few_pixels': point['minimum_neighbor_pixels'] = 1
    if change == 'above_threshold': point['value'] = 0.9
    assert field_review_candidate(data) is None
