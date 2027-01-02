"""Free read-only connector smoke. No DB connections, persistence, images or model requests."""
import json

from app.intelligence.fashion_sources import met_records

if __name__ == '__main__':
    records, checkpoint = met_records({})
    print(json.dumps({'connector': 'met_open_access', 'records': len(records), 'checkpoint': checkpoint,
                      'historical_only': all(r['historical'] for r in records),
                      'source_urls': [r['source_url'] for r in records]}))
