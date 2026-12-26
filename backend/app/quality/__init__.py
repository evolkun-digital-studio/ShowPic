"""Garment intelligence and garment quality checks (owner P3).

- structure.py  - Garment Structural Intelligence V2: what the uploaded garment is built like, each attribute with
                  its confidence, visibility and source. Unknown stays unknown: nothing here guesses.
- checks.py     - measures the GENERATED garment against those attributes, never against the planned edit mask
- inspector.py  - optional vision-model reader for what geometry cannot see (fastenings, pockets, logos, labels)
"""
