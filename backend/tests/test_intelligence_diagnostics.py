from app.intelligence.diagnostics import measured_failures


def test_unknown_or_unmapped_quality_checks_are_never_reported_as_verified_defects():
    assert measured_failures({'checks': [{'name': 'logo_text_match', 'verdict': 'UNKNOWN'},
        {'name': 'arbitrary_external_claim', 'verdict': 'FAIL'}, {'name': 'garment_bound', 'verdict': 'PASS'}]}) == []
    result = measured_failures({'checks': [{'name': 'protected_pixels_unchanged', 'verdict': 'FAIL',
                                         'metric': 24, 'calibrated': True, 'producer': 'deterministic-pixel-check'}]})
    assert result[0]['code'] == 'UNAUTHORIZED_EDIT'
    assert result[0]['metric'] == 24 and result[0]['probable_cause'] is None
