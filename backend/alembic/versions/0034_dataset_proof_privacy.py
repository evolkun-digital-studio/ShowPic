"""Keep scanner upload proofs out of consented training metadata views."""
import importlib.util
from pathlib import Path

from alembic import op

revision = '0034'
down_revision = '0033'
branch_labels = None
depends_on = None


def previous_view():
    spec = importlib.util.spec_from_file_location('dataset_0026', Path(__file__).with_name('0026_model_identities.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._without_identity_shoots(module._record_view_sql())


def upgrade():
    op.execute("""
    CREATE FUNCTION public.showpic_training_attributes(document jsonb) RETURNS jsonb
    LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog AS $$
    DECLARE result jsonb;
    BEGIN
      IF document IS NULL THEN RETURN NULL; END IF;
      IF jsonb_typeof(document) = 'object' THEN
        SELECT COALESCE(jsonb_object_agg(key, public.showpic_training_attributes(value)), '{}'::jsonb)
        INTO result FROM jsonb_each(document)
        WHERE key <> ALL(ARRAY['verification', 'garment_verification', 'source_keys', 'clean_key',
                              'back_source_key', 'uploaded_by', 'retired_source_hashes']);
        RETURN result;
      ELSIF jsonb_typeof(document) = 'array' THEN
        SELECT COALESCE(jsonb_agg(public.showpic_training_attributes(value) ORDER BY ordinal), '[]'::jsonb)
        INTO result FROM jsonb_array_elements(document) WITH ORDINALITY AS items(value, ordinal);
        RETURN result;
      END IF;
      RETURN document;
    END $$
    """)
    sql = previous_view()
    for expression in ('g.garment_json', 's.preset_snapshot'):
        if sql.count(expression) != 1:
            raise RuntimeError('Dataset view column anchor changed')
        sql = sql.replace(expression, f'public.showpic_training_attributes({expression})')
    op.execute(sql)


def downgrade():
    op.execute(previous_view())
    op.execute('DROP FUNCTION public.showpic_training_attributes(jsonb)')
