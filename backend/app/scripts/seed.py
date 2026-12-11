"""Seed the starter presets. Safe to run on every deploy (upserts by slug)."""

from sqlalchemy.dialects.postgresql import insert

from app.db.models import Preset
from app.db.session import sync_session

PRESETS = [
    {
        "slug": "studio-white",
        "name": "Studio white",
        "kind": "studio",
        "credits_per_image": 1,
        "prompt_template": "Full-length catalogue photo of the model wearing the Apparel in a bright white photo studio, the Apparel clearly the hero of the image, sharp focus on the Apparel.",
        "params": {"description": "Clean marketplace shot on white", "aspect": "2:3"},
    },
    {
        "slug": "studio-grey",
        "name": "Studio grey editorial",
        "kind": "studio",
        "credits_per_image": 1,
        "prompt_template": "Editorial fashion photo in a studio with a warm light-grey seamless backdrop, directional key light with soft fill, three-quarter framing from knees up, the Apparel clearly visible.",
        "params": {"description": "Editorial look for product pages", "aspect": "2:3"},
    },
    {
        "slug": "street-lifestyle",
        "name": "City street",
        "kind": "lifestyle",
        "credits_per_image": 2,
        "prompt_template": "Lifestyle fashion photo on a real, quiet European city street in daylight, stone buildings and shop fronts, the model walking naturally, full body in frame, the Apparel in sharp focus.",
        "params": {"description": "Social-ready outdoor scene", "aspect": "4:5"},
    },
    {
        "slug": "flatlay-linen",
        "name": "Flat lay on linen",
        "kind": "flatlay",
        "credits_per_image": 1,
        "prompt_template": "Overhead flat-lay product photo of the Apparel neatly arranged on natural off-white linen, sleeves arranged naturally, nothing covering the Apparel.",
        "params": {"description": "No model; works for kidswear too", "aspect": "1:1"},
    },
    # Gen Z scenes
    {
        "slug": "seoul-street",
        "name": "Seoul street",
        "kind": "lifestyle",
        "credits_per_image": 2,
        "prompt_template": "Street fashion photo in a trendy Seoul neighbourhood like Seongsu or Hongdae, cafe fronts and signage, natural daylight, full body, candid.",
        "params": {"description": "Trendy Seongsu / Hongdae street look", "aspect": "4:5"},
    },
    {
        "slug": "urban-night",
        "name": "Urban night",
        "kind": "lifestyle",
        "credits_per_image": 2,
        "prompt_template": "Night street fashion photo under real city lights and shop neon, wet pavement reflections, slight motion, full body, Apparel well lit.",
        "params": {"description": "City lights, neon and wet pavement", "aspect": "4:5"},
    },
    {
        "slug": "skatepark",
        "name": "Skatepark",
        "kind": "lifestyle",
        "credits_per_image": 2,
        "prompt_template": "Candid photo at a concrete skatepark on a bright afternoon, relaxed Gen Z vibe, full body, Apparel in focus.",
        "params": {"description": "Relaxed concrete skatepark afternoon", "aspect": "4:5"},
    },
    {
        "slug": "rooftop-golden",
        "name": "Rooftop golden hour",
        "kind": "lifestyle",
        "credits_per_image": 2,
        "prompt_template": "Rooftop at golden hour with a city skyline softly blurred behind, warm natural light, full body.",
        "params": {"description": "Warm sunset light over a skyline", "aspect": "4:5"},
    },
    {
        "slug": "concrete-studio",
        "name": "Concrete studio",
        "kind": "studio",
        "credits_per_image": 1,
        "prompt_template": "Minimal raw-concrete studio with a single hard light creating crisp shadows, editorial streetwear lookbook framing.",
        "params": {"description": "Hard-light streetwear lookbook", "aspect": "2:3"},
    },
]


def main() -> None:
    with sync_session() as db:
        for p in PRESETS:
            stmt = (
                insert(Preset)
                .values(**p)
                .on_conflict_do_update(
                    index_elements=["slug"],
                    set_={k: p[k] for k in ("name", "kind", "prompt_template", "params", "credits_per_image")},
                )
            )
            db.execute(stmt)
    print(f"seeded {len(PRESETS)} presets")


if __name__ == "__main__":
    main()
