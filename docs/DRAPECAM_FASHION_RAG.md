# Structured fashion retrieval

Current retrieval is deliberately limited to typed, approved observations and evidence-backed trend
snapshots. `styling.retrieve_observations()` filters enabled sources, metadata permission, anchor subtype
and fixture exclusion, and deduplicates document hashes. `trends.current_trends()` rejects expired or
insufficient snapshots and invalidates a cached statistic immediately when any contributing source is
disabled. Only typed components enter prompt construction; source text/URLs cannot issue instructions.

The fashion-retrieval switch is independent of ingestion and learning. Eligible unreferenced studio
plans can consume retrieved components/trends; unavailable retrieval preserves normal generation.
Historical museum records can provide historical garment knowledge and never become current trends.
Colour preferences are scoped to the current workspace and require the user's opt-in; explicit current
instructions take priority. No other customer's images, preferences or comments enter a plan.

`retrieval.find_similar_garments()` provides tenant/category/exact-model-space pgvector retrieval.
Embeddings are keyed by asset hash and encoder manifest/version, normalized, dimension-checked and
background-extracted. HNSW graphs are created for exact model namespaces, never shared merely because
dimensions match; exact filtered queries remain available without index DDL privileges. Test vectors prove query
isolation; they are not model inference evidence. Reviewed neural weights remain unavailable.

The six broader requested retrieval families—verified successful outfits, similar generation failures,
compatible learned components, current live trends, personalized learned outfits and visual fashion
observations—are not all implemented as a validated combined neural RAG system. There is no claim that
generated outputs automatically become correct retrieval memory. That requires reviewed labels,
permissions, garment-region embeddings and real model/resource validation.
