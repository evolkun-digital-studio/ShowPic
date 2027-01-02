import pytest

from app.intelligence.embeddings import Embedding, EmbeddingUnavailable, LocalVisualEncoder


def test_embeddings_are_normalized_and_spaces_are_never_interchanged():
    one = Embedding.validated("model@v1", [3, 4], 2)
    assert one.values == pytest.approx((0.6, 0.8))
    assert one.similarity(one) == pytest.approx(1)
    with pytest.raises(ValueError, match="Incompatible"):
        one.similarity(Embedding.validated("model@v2", [3, 4], 2))
    for invalid in ([0, 0], [1], [float("nan"), 2], [float("inf"), 1]):
        with pytest.raises(ValueError):
            Embedding.validated("model@v1", invalid, 2)


def test_missing_weights_return_unavailable_without_fabricated_vectors(tmp_path):
    model = LocalVisualEncoder(tmp_path)
    assert model.status() == {"status": "unavailable", "reason": "LOCAL_MODEL_MANIFEST_MISSING",
                              "inference_verified": False}
    with pytest.raises(EmbeddingUnavailable):
        model.extract([b"not-used"])


def test_pgvector_retrieval_filters_workspace_category_and_model_space(database):
    import uuid
    from app.db.models import Apparel, Workspace
    from app.db.session import sync_session
    from app.intelligence.models import GarmentEmbedding
    from app.intelligence.retrieval import ensure_space_index, find_similar_garments
    with sync_session() as db:
        one, two = Workspace(name="Vector owner"), Workspace(name="Private neighbor")
        db.add_all([one, two]); db.flush()
        expected = None
        for owner, space, category in ((one, 'test@v1', 'shirt'), (two, 'test@v1', 'shirt'),
                                        (one, 'test@v2', 'shirt'), (one, 'test@v1', 'jeans')):
            garment = Apparel(workspace_id=owner.id, name='Synthetic vector fixture', category=category,
                              status='VERIFIED', source_keys=[])
            db.add(garment); db.flush()
            db.add(GarmentEmbedding(workspace_id=owner.id, garment_id=garment.id, space=space,
                dimension=2, content_hash=uuid.uuid4().hex, vector=[0.6, 0.8]))
            if owner is one and space == 'test@v1' and category == 'shirt':
                expected = str(garment.id)
        db.flush()
        results = find_similar_garments(db, one.id, Embedding.validated('test@v1', [3, 4], 2), category='shirt')
        assert [row['garment_id'] for row in results] == [expected]
        assert results[0]['cosine_distance'] == pytest.approx(0, abs=1e-6)
        from sqlalchemy import text
        index = ensure_space_index(db, 'test@v1', 2)
        definition = db.scalar(text('SELECT indexdef FROM pg_indexes WHERE indexname=:name'), {'name': index})
        assert "'test@v1'::text" in definition and '(space)::text' in definition and 'dimension = 2' in definition


def _manifest(directory, family):
    import json
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text(json.dumps({"family": family, "model_id": f"test/{family}",
        "revision": "abc", "dimension": 4, "license": "mit", "files": {"config.json": "0" * 64}}))
    return directory


def test_all_four_encoder_families_are_registered_in_separate_spaces():
    from app.intelligence.embeddings import MODELS
    assert set(MODELS) == {"dinov2", "openclip", "siglip2", "fashionclip"} == LocalVisualEncoder.FAMILIES
    assert {m.label for m in MODELS.values()} == {"DINOv2", "OpenCLIP", "SigLIP 2", "FashionCLIP"}
    assert len({m.model_id for m in MODELS.values()}) == 4


def test_discover_finds_one_encoder_per_family_under_a_root(tmp_path):
    from app.intelligence.embeddings import discover
    for family in ("dinov2", "openclip", "siglip2", "fashionclip"):
        _manifest(tmp_path / family, family)
    _manifest(tmp_path / "zz-duplicate", "dinov2")      # a second DINOv2 is ignored, never a second space
    _manifest(tmp_path / "unknown", "resnet")           # families outside the reviewed list are ignored
    (tmp_path / "empty").mkdir()
    found = discover(tmp_path)
    assert set(found) == {"dinov2", "openclip", "siglip2", "fashionclip"}
    assert found["dinov2"].directory == (tmp_path / "dinov2").resolve()


def test_discover_accepts_a_single_model_directory_and_nothing(tmp_path):
    from app.intelligence.embeddings import discover
    single = _manifest(tmp_path / "one", "fashionclip")
    assert set(discover(single)) == {"fashionclip"}
    assert discover("") == {} and discover(tmp_path / "missing") == {}


def test_discovered_encoder_with_bad_files_stays_unavailable(tmp_path):
    from app.intelligence.embeddings import discover
    _manifest(tmp_path / "dinov2", "dinov2")            # lists config.json, which does not exist
    status = discover(tmp_path)["dinov2"].status()
    assert status["status"] == "unavailable" and status["reason"] == "LOCAL_MODEL_VALIDATION_FAILED"


def test_fetch_script_reads_the_vector_size_each_family_returns():
    from app.scripts.fetch_embedding_models import dimension
    assert dimension("dinov2", {"hidden_size": 768}) == 768
    assert dimension("siglip2", {"vision_config": {"hidden_size": 768}, "text_config": {"hidden_size": 1024}}) == 768
    assert dimension("openclip", {"projection_dim": 512}) == 512
    assert dimension("fashionclip", {"projection_dim": 512}) == 512
