import pytest

from app.scripts import export_dataset as exporter


def test_operational_source_proofs_are_removed_without_weakening_unexpected_leak_guard():
    row = {'output_id': 'example', 'garment_attributes': {'category': 'shirt',
        'verification': {'source_keys': ['ws/private/uploads/a.png']}, 'uploaded_by': 'private-user',
        'back_source_key': 'ws/private/garment-assets/back.png'},
        'preset_snapshot': {'slug': 'studio-white', 'garment_verification': {'workspace_id': 'private'}},
        'prompt_text': 'Keep the product unchanged'}
    clean = exporter._normalise(dict(row))
    assert clean['garment_attributes'] == {'category': 'shirt'}
    assert clean['preset_snapshot'] == {'slug': 'studio-white'}
    exporter.check_no_raw_ids([clean], set())
    with pytest.raises(exporter.ExportError, match='storage key'):
        exporter.check_no_raw_ids([{**clean, 'prompt_text': 'unexpected ws/private/outputs/a.png'}], set())
