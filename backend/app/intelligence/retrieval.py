"""Garment-only retrieval; no whole-photo, histogram or cross-account substitution."""
import hashlib
from functools import lru_cache

from sqlalchemy import Column, Index, Integer, MetaData, String, Table, and_, cast, select
from sqlalchemy.dialects.postgresql import insert
from pgvector.sqlalchemy import Vector

from app.core import storage
from app.core.config import settings
from app.db.models import Apparel, TrainingConsent
from app.db.session import sync_session
from app.intelligence.embeddings import Embedding, LocalVisualEncoder
from app.intelligence.models import GarmentEmbedding, IntelligenceControl
from app.learning.runtime import context


def ensure_space_index(db, space, dimension):
    if not 1 <= dimension <= 2048 or not space or len(space) > 240:
        raise ValueError('Invalid embedding namespace')
    # Temporary SQLAlchemy metadata avoids accumulating runtime Index objects on the ORM's global table.
    table = Table('garment_embeddings', MetaData(), Column('vector', Vector()), Column('space', String()),
                  Column('dimension', Integer()))
    name = 'ix_garment_space_' + hashlib.sha256(f'{space}:{dimension}'.encode()).hexdigest()[:20]
    index = Index(name, cast(table.c.vector, Vector(dimension)).label('embedding'), postgresql_using='hnsw',
        postgresql_ops={'embedding': 'vector_cosine_ops'},
        postgresql_where=and_(table.c.space == space, table.c.dimension == dimension))
    index.create(db.connection(), checkfirst=True)
    return name


@lru_cache(maxsize=1)
def encoder():
    return LocalVisualEncoder(settings.intelligence_embedding_model_dir)


def extract_garment(garment_id):
    if not settings.intelligence_enabled:
        return 'disabled'
    from app.ai.garment_analysis import require_verified
    with sync_session() as db:
        controls = db.get(IntelligenceControl, 1)
        garment = db.get(Apparel, garment_id)
        if not controls or not controls.flags.get('embedding_extraction') or garment is None:
            return 'disabled'
        allowed = context(db, garment.workspace_id)
        consent = db.get(TrainingConsent, garment.workspace_id) if allowed else None
        if not (consent and consent.policy_version == settings.training_consent_policy_version
                and consent.granted_at >= allowed[1].ml_consent_at):
            return 'consent_required'
        key, workspace_id, epoch, revision = garment.clean_key, garment.workspace_id, allowed[1].ml_consent_at, allowed[0].revision
        require_verified(garment)
    raw = storage.get_bytes(key)
    digest = hashlib.sha256(raw).hexdigest()
    # Loading checks local artifacts, never fetches weights. Absence is an honest unavailable result.
    from app.intelligence.embeddings import EmbeddingUnavailable
    try:
        provider = encoder()
        status = provider.status()
        if status['status'] != 'loaded':
            return status
        with sync_session() as db:
            if db.scalar(select(GarmentEmbedding.id).where(GarmentEmbedding.garment_id == garment_id,
                    GarmentEmbedding.space == status['space'], GarmentEmbedding.content_hash == digest)):
                return 'cached'
        vector = provider.extract([raw])[0]
    except EmbeddingUnavailable as exc:
        return {'status': 'unavailable', 'reason': str(exc)}
    with sync_session() as db:
        allowed = context(db, workspace_id, lock=True)
        controls = db.get(IntelligenceControl, 1)
        garment = db.get(Apparel, garment_id, populate_existing=True)
        consent = db.get(TrainingConsent, workspace_id)
        if not (allowed and controls and controls.flags.get('embedding_extraction') and consent
                and consent.policy_version == settings.training_consent_policy_version
                and consent.granted_at >= epoch and allowed[1].ml_consent_at == epoch
                and allowed[0].revision == revision and garment and garment.clean_key == key):
            return 'stale'
        db.execute(insert(GarmentEmbedding).values(workspace_id=workspace_id, garment_id=garment_id,
            space=vector.space, dimension=len(vector.values), content_hash=digest,
            vector=list(vector.values)).on_conflict_do_nothing(constraint='uq_garment_embedding_asset_space'))
        # Exact filtered retrieval still works if the deployment reserves index DDL for administrators.
        try:
            with db.begin_nested():
                ensure_space_index(db, vector.space, len(vector.values))
        except Exception:
            import logging
            logging.getLogger(__name__).warning('Per-space ANN index unavailable; exact tenant-space filtering remains active')
    return 'stored'


def find_similar_garments(db, workspace_id, query: Embedding, *, category=None, limit=10):
    dimension = len(query.values)
    checked = Embedding.validated(query.space, query.values, dimension)
    distance = cast(GarmentEmbedding.vector, Vector(dimension)).cosine_distance(list(checked.values))
    statement = select(GarmentEmbedding.garment_id, distance.label('distance')).join(
        Apparel, Apparel.id == GarmentEmbedding.garment_id).where(
        GarmentEmbedding.workspace_id == workspace_id, Apparel.workspace_id == workspace_id,
        GarmentEmbedding.space == query.space, GarmentEmbedding.dimension == dimension,
        Apparel.status == 'VERIFIED')
    if category:
        statement = statement.where(Apparel.category == category)
    return [{'garment_id': str(row.garment_id), 'cosine_distance': float(row.distance), 'space': query.space}
            for row in db.execute(statement.order_by(distance).limit(min(50, max(1, limit))))]
