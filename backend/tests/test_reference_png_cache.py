"""Reference encoding reuse, freshness and resource bounds; no generation-quality claims."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app.ai import style_library as library
from tests.conftest import Apparel_photo


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch):
    monkeypatch.setattr(library, '_png_cache', OrderedDict())


def test_concurrent_outputs_reuse_encoding_but_read_current_metadata(monkeypatch):
    raw = Apparel_photo(size=(128, 192))
    reads, encodes = [], []
    monkeypatch.setattr(library, 'get_entry', lambda entry_id: reads.append(entry_id)
        or {'id': entry_id, 'file': 'style-library/immutable-photo.jpg'})
    monkeypatch.setattr(library, 'original_photo', lambda entry: raw)
    original = library.imaging.reencode

    def encode(photo):
        encodes.append(photo)
        return original(photo)

    monkeypatch.setattr(library.imaging, 'reencode', encode)
    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(library.library_png, ['reference'] * 4))
    assert len(encodes) == 1 and len(reads) == 4
    assert all(result == results[0] for result in results)


def test_admin_photo_replacement_is_visible_without_restart(monkeypatch):
    current = {'id': 'reference', 'file': 'style-library/first.jpg'}
    monkeypatch.setattr(library, 'get_entry', lambda entry_id: dict(current))
    monkeypatch.setattr(library, 'original_photo', lambda entry: entry['file'].encode())
    monkeypatch.setattr(library.imaging, 'reencode', lambda raw: (raw, {}))
    first = library.library_png('reference')
    current['file'] = 'style-library/replacement.jpg'
    assert library.library_png('reference') != first


def test_seed_changes_and_missing_entries_are_not_hidden(monkeypatch, tmp_path):
    photo = tmp_path / 'photo.jpg'
    photo.write_bytes(b'first')
    entry = {'id': 'seed', 'file': photo.name}
    monkeypatch.setattr(library, 'IMAGES_DIR', tmp_path)
    monkeypatch.setattr(library, '_data', lambda: {'entries': [entry]})
    monkeypatch.setattr(library, 'get_entry', lambda entry_id: dict(entry))
    monkeypatch.setattr(library, 'original_photo', lambda entry: photo.read_bytes())
    monkeypatch.setattr(library.imaging, 'reencode', lambda raw: (raw, {}))
    assert library.library_png('seed') == b'first'
    photo.write_bytes(b'second-longer')
    assert library.library_png('seed') == b'second-longer'
    monkeypatch.setattr(library, 'get_entry', lambda entry_id: None)
    with pytest.raises(KeyError):
        library.library_png('seed')


def test_byte_and_entry_budgets_and_oversize_bypass(monkeypatch):
    monkeypatch.setattr(library, 'PNG_CACHE_BYTES', 10)
    monkeypatch.setattr(library, 'PNG_CACHE_ENTRIES', 2)
    monkeypatch.setattr(library, 'get_entry', lambda entry_id:
        {'id': entry_id, 'file': f'style-library/{entry_id}.jpg'})
    monkeypatch.setattr(library, 'original_photo', lambda entry:
        b'x' * (11 if entry['id'] == 'oversize' else 4))
    monkeypatch.setattr(library.imaging, 'reencode', lambda raw: (raw, {}))
    for entry_id in ('one', 'two', 'three', 'oversize'):
        library.library_png(entry_id)
    assert len(library._png_cache) == 2
    assert sum(map(len, library._png_cache.values())) <= 10
    assert {key[0] for key in library._png_cache} == {'two', 'three'}


def test_distinct_photos_do_not_wait_for_each_others_encoding(monkeypatch):
    barrier = Barrier(2)
    monkeypatch.setattr(library, 'get_entry', lambda entry_id:
        {'id': entry_id, 'file': f'style-library/{entry_id}.jpg'})
    monkeypatch.setattr(library, 'original_photo', lambda entry: entry['id'].encode())

    def encode(raw):
        barrier.wait(timeout=5)
        return raw, {}

    monkeypatch.setattr(library.imaging, 'reencode', encode)
    with ThreadPoolExecutor(max_workers=2) as workers:
        assert list(workers.map(library.library_png, ['one', 'two'])) == [b'one', b'two']


def test_failed_encoding_does_not_poison_future_requests(monkeypatch):
    monkeypatch.setattr(library, 'get_entry', lambda entry_id:
        {'id': entry_id, 'file': 'style-library/retry.jpg'})
    monkeypatch.setattr(library, 'original_photo', lambda entry: b'photo')
    calls = []

    def encode(raw):
        calls.append(raw)
        if len(calls) == 1:
            raise ValueError('temporary read failure')
        return raw, {}

    monkeypatch.setattr(library.imaging, 'reencode', encode)
    with pytest.raises(ValueError, match='temporary read failure'):
        library.library_png('reference')
    assert library.library_png('reference') == b'photo'
    assert len(calls) == 2 and not library._png_inflight
