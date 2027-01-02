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
