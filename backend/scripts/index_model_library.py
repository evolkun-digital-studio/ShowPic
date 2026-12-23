"""Tag the model reference library and rebuild scenarios. Run again whenever images are added or removed.

python scripts/index_model_library.py [--library PATH] [--force] [--from-json model_library.json]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # backend/ on the path for `app`

from app.modules.scenarios.indexer import main  # noqa: E402

if __name__ == "__main__":
    main(sys.argv[1:])
