# Fashion source ingestion

Implemented in `app/intelligence/fashion_sources.py`, `fashion_schema.py`, `fashion_models.py`,
the intelligence router and worker. Storage is metadata-only. No retailer scraping, social scraping,
authentication bypass, external image replacement or external image-model training is enabled.

```mermaid
flowchart LR
  Approval[Admin permission record] --> Source[Disabled source registration]
  Source --> Enable[Explicit source enable]
  Enable --> Outbox[Due job in durable outbox]
  Outbox --> Fetch[Fixed connector and DNS-pinned HTTPS]
  Fetch --> Schema[Validate closed fashion schema]
  Schema --> Dedup[Source ID and document hash]
  Dedup --> Observations[Attributed fashion observations]
  Fetch --> Runs[Crawl status, checkpoint and backoff]
```

The working live connector is the **Met Open Access API**, verified on 2027-01-01 with two historical
garment metadata records. Evidence: `evidence/drapecam-ai/met-open-access-probe.json`. The connector uses
the documented paginated `/public/collection/v1.1/search` and bounded object lookups. It retains source
URLs and marks every record historical, with no fabricated publication date. It is not a current-trends
source. Reviewed primary documentation: [API](https://metmuseum.github.io/) and
[terms](https://www.metmuseum.org/policies/terms-and-conditions).

HTTP is restricted to the fixed API hostname and HTTPS/443. All DNS answers must be public unicast;
the connection pins a checked address while TLS validates the original hostname. Userinfo, private,
loopback, link-local, multicast/reserved addresses and redirects are rejected. Timeouts are ten seconds;
JSON bodies are bounded to 2 MB. Only typed categories, colours, fits and aesthetic enums enter fashion
facts. Arbitrary external instructions and image URLs never enter prompts or become fetch targets.

Sources record license, terms URL, reviewer and review time. Registration starts disabled.
Trend calculations use an explicitly reviewed independent publisher group; unknown groups do not count
as independent evidence. Dataset observations can carry canonical product IDs to deduplicate the same
product across different documents/sources. Near-duplicate visual product detection remains unavailable.
Imports and workers reject disabled/unapproved sources. Runtime flags are rechecked before persistence. Source
claims and last successful crawls are database facts, not simulated dashboard values. Met batches contain
at most two records and repeat no more often than daily; failures get exponential backoff. Interrupted
claims expire after five minutes. The beat scheduler checks due sources once a minute; the worker owns
network work, independently of generation. Crawled data is deduplicated by source/external ID; trend
analysis additionally deduplicates document hashes across sources.

An authorized dataset connector accepts typed imports of 1–200 observations. Required fields include
`external_id`, SHA-256 `content_hash`, HTTPS `source_url` and `attributes.components`. `published_at` is
timezone-aware or null; future dates are rejected. `fixture=true` excludes development data from live
trends and retrieval. Do not set it false for development examples in a running application.

```json
{
  "records": [{
    "external_id": "authorized-catalogue-record-1",
    "content_hash": "0000000000000000000000000000000000000000000000000000000000000000",
    "source_url": "https://example.org/licensed-record",
    "attributes": {"components": [{"slot": "upper", "category": "shirt", "color": "blue"}]},
    "historical": false,
    "fixture": true,
    "published_at": null
  }]
}
```

The hash above is an illustrative placeholder, not a verified document hash. Sources such as Google,
Pinterest, social APIs, Vogue and retailers have not been enabled: approved access/credentials, current
terms and data rights are still required. There is no operational current-fashion live feed.

See [continuous learning](DRAPECAM_CONTINUOUS_LEARNING.md) for exact local commands and the migration
list. `test_fashion_sources.py` covers permissions, source switches, SSRF, imports, duplicate prevention,
failure backoff and recovery. No fixtures are represented as live fashion evidence.
