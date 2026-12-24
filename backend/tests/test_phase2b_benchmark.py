"""Phase 2B: benchmark collection, blinded rating tool, agreement/consensus, manifest integrity, evaluator outputs.
No labels are invented anywhere: every rating here is an explicit test fixture."""

import hashlib
import json
import threading
import urllib.error
import urllib.request
import uuid
from argparse import Namespace
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import update

from app.ai.fidelity import annotation as an
from app.ai.fidelity import collection as col
from app.ai.fidelity import metrics as fm
from app.ai.fidelity import rater_app
from app.ai.fidelity.benchmark import Rating, load_pairs
from app.db.models import Workspace
from app.db.session import sync_session
from tests.conftest import signup
from tests.test_flow import ready_Apparel
from tests.test_phase1 import new_shoot, workspace_of
from tests.test_phase2_vision import _rated_pair, _write, fake_registry

aio = pytest.mark.asyncio(loop_scope="session")
SECRET_WORDS = ("@example.com", "Test Brand")


# ---------------------------------------------------------------- agreement / consensus
def test_krippendorff_alpha_known_values():
    assert fm.krippendorff_alpha([[1, 1], [3, 3], [5, 5]]) == pytest.approx(1)
    assert fm.krippendorff_alpha([[1, 0], [0, 1], [1, 1], [0, 0]], "nominal") == pytest.approx(0.125)
    assert fm.krippendorff_alpha([[3], [4]]) is None  # nothing pairable
    assert fm.krippendorff_alpha([[1, 5], [5, 1], [1, 5]]) < 0  # systematic disagreement


def _r(rater, overall, keep=None, redo=None, reasons=(), **dims):
    keep = overall >= 4 if keep is None else keep
    redo = (overall <= 2) if redo is None else redo
    base = {"colour": overall, "material": overall, "construction": overall, "silhouette": overall,
            "logo": None, "print": None}
    base.update(dims)
    return Rating(rater_id=rater, blinded=True, overall_identity=overall, realism=4, keep_intent=keep,
                  redo_intent=redo, failure_reasons=list(reasons), **base)


def test_strong_conflicts_are_detected_not_averaged():
    assert an.is_conflict([_r("a", 5), _r("b", 2)]) == "overall_identity_range"
    assert an.is_conflict([_r("a", 4, keep=True, redo=False), _r("b", 3, keep=False, redo=True)]) == "keep_vs_redo"
    assert an.is_conflict([_r("a", 4), _r("b", 3, keep=False, redo=False)]) is None


def test_consensus_rules():
    tie = an.consensus([_r("a", 4), _r("b", 3, keep=False)])
    assert not tie["acceptable"] and tie["severity"] == "minor"  # x.5 rounds down: a tie counts as changed
    good = an.consensus([_r("a", 5), _r("b", 4)])
    assert good["acceptable"] and good["severity"] == "none" and good["failure_types"] == []
    assert good["labels"]["logo"] == "not_applicable" and good["labels"]["category"] == "uncertain"
    bad = an.consensus([_r("a", 2, reasons=["wrong_colour", "missing_logo"]), _r("b", 1, reasons=["wrong_colour"]),
                        _r("c", 2, reasons=["other"])])
    assert bad["severity"] == "major" and bad["failure_types"] == ["COLOUR_CHANGED"]  # reason needs >= half
    assert bad["labels"]["colour"] == "fail"
    adj = an.consensus([_r("a", 5), _r("b", 2)], {"acceptable": False, "severity": "critical",
                                                  "failure_types": ["LOGO_CHANGED"]})
    assert adj == {**adj, "acceptable": False, "severity": "critical", "failure_types": ["LOGO_CHANGED"]}


def test_rating_input_rejects_keep_and_redo_together():
    data = an.RatingInput(pair_id="a" * 16, colour=3, material=3, construction=3, silhouette=3, overall_identity=3,
                          realism=3, keep=True, redo=True)
    with pytest.raises(ValueError):
        data.to_rating("r1")
    with pytest.raises(ValueError):
        an.check_rater("../etc")


# ---------------------------------------------------------------- selection
def _cand(gid, aid, outcome, category="jacket", tones=("dark",)):
    return col.Candidate(attempt_id=aid, garment_id=gid, workspace_id="w", shoot_id="s", output_id=f"o{aid}",
                         attempt_number=1, source_key=f"src{gid}", candidate_key=f"c{aid}", category=category,
                         tones=list(tones), provider="mock", provider_model="m", prompt_version="p",
                         source_versions={}, qa_version="v", qa_score=0.8, selected=outcome != "discarded_qa",
                         outcome=outcome, redo_reason=None)


def test_selection_keeps_bad_generations_and_spreads_strata():
    cands = []
    for g in range(6):  # 6 jackets, mostly kept
        cands += [_cand(f"j{g}", f"j{g}-{i}", "kept") for i in range(5)]
    cands += [_cand("j0", "j0-bad", "redone"), _cand("j0", "j0-dis", "discarded_qa")]
    cands += [_cand("t0", "t0-0", "kept", category="trousers", tones=("light",))]
    picked = col.select_pairs(cands, salt="s" * 16, max_garments=3, per_garment=4)
    garments = {c.garment_id for c in picked}
    assert len(garments) == 3 and "t0" in garments and "j0" in garments  # rare stratum + garment with bad first
    j0 = [c.outcome for c in picked if c.garment_id == "j0"]
    assert {"redone", "discarded_qa"} <= set(j0) and len(j0) == 4
    assert picked == col.select_pairs(cands, salt="s" * 16, max_garments=3, per_garment=4)  # deterministic


def test_composition_reports_gaps_explicitly():
    comp = col.composition([{"garment_ref": "g1", "category": "jacket", "tones": ["dark"], "outcome": "kept",
                             "material": "denim", "attributes": ["logo"]}])
    assert "trousers" in comp["missing_categories"] and "leather" in comp["missing_materials"]
    assert "printed" in comp["missing_attributes"] and comp["likely_bad_share"] == 0


# ---------------------------------------------------------------- benchmark directory fixture
def _bench(tmp_path: Path, n=6) -> Path:
    root = tmp_path / "bench"
    (root / "images").mkdir(parents=True)
    rows = []
    for i in range(n):
        g = f"{i // 2:016x}"
        src = root / f"images/{hashlib.sha256(b's' + bytes([i // 2])).hexdigest()[:16]}.png"
        if not src.exists():
            Image.new("RGB", (64, 64), (40 * (i // 2), 60, 120)).save(src)
        gen = root / f"images/{hashlib.sha256(b'g' + bytes([i])).hexdigest()[:16]}.png"
        Image.new("RGB", (64, 64), (40 * (i // 2), 60, 120 + i)).save(gen)
        ssha, gsha = (hashlib.sha256(p.read_bytes()).hexdigest() for p in (src, gen))
        pid = f"{i + 1:016x}"
        rows.append({
            "pair_id": pid, "garment_ref": g, "category": "jacket", "tones": ["dark"], "outcome": "kept",
            "source": {"path": str(src.relative_to(root)), "sha256": ssha},
            "generated": {"path": str(gen.relative_to(root)), "sha256": gsha},
            "consent": {"status": "approved", "scope": "garment_fidelity_benchmark", "record_id": "ws-ml-consent:x"},
            "lineage": {"workspace_ref": "w" * 16, "garment_ref": g, "shoot_ref": "s" * 16, "output_ref": f"o{pid}",
                        "attempt_ref": f"a{pid}", "attempt_number": 1, "source_sha256": ssha, "provider": "mock",
                        "provider_model": "mock-1", "qa_version": "colour-palette-v1", "production_qa_score": 0.91,
                        "selected": True, "outcome": "kept"},
        })
    (root / "candidates.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return root


def _rate(store, rater, pair_id, overall, **kw):
    body = {"pair_id": pair_id, "colour": overall, "material": overall, "construction": overall,
            "silhouette": overall, "overall_identity": overall, "realism": 4, "keep": overall >= 4,
            "redo": overall <= 2, "logo": None, "print": None, **kw}
    store.submit("rate", rater, body)


def test_rater_view_is_blinded_and_per_rater(tmp_path):
    store = rater_app.Store(_bench(tmp_path))
    a = store.next_item("rate", "alice")
    assert set(a["item"]) == {"id", "left", "right"} and a == {**a, "done": 0, "total": 6}
    blob = json.dumps(a)
    for leak in ("lineage", "production_qa_score", "outcome", "provider", "0.91", "garment_ref"):
        assert leak not in blob
    orders = {r: [] for r in ("alice", "bob")}
    for rater in orders:
        for _ in range(6):
            item = store.next_item("rate", rater)["item"]
            orders[rater].append(item["id"])
            _rate(store, rater, item["id"], 4)
    assert sorted(orders["alice"]) == sorted(orders["bob"]) and orders["alice"] != orders["bob"]
    assert store.next_item("rate", "carol")["done"] == 0  # others' answers never count for a new rater
    with pytest.raises(ValueError):
        _rate(store, "alice", "f" * 16, 4)  # unknown pair
    with pytest.raises(ValueError):
        _rate(store, "alice", orders["alice"][0], 3, keep=True, redo=True)


def test_preference_mode_records_the_variant_not_the_side(tmp_path):
    root = _bench(tmp_path)
    (root / "pref_images").mkdir()
    item = {"item_id": "e" * 16, "pair_id": "x", "raw": "pref_images/" + "1" * 16 + ".png",
            "exclusive": "pref_images/" + "2" * 16 + ".png"}
    (root / "prefs_items.jsonl").write_text(json.dumps(item) + "\n")
    store = rater_app.Store(root)
    names = [f"r{i}" for i in range(40)]
    lefts = [n for n in names if rater_app.exclusive_on_left(n, item["item_id"])]
    rights = [n for n in names if not rater_app.exclusive_on_left(n, item["item_id"])]
    assert lefts and rights  # the side really depends on the rater
    for rater in lefts[:2] + rights[:2]:
        shown = store.next_item("pref", rater)["item"]
        excl_side = "left" if shown["left"] == item["exclusive"] else "right"
        store.submit("pref", rater, {"item_id": item["item_id"], "choice": excl_side})
    summary = an.preference_summary(root)
    assert summary["votes"] == {"exclusive": 4} and summary["exclusive_preferred_share"] == 1.0
    sides = {r["exclusive_side"] for p in (root / "prefs").glob("*.jsonl") for r in an.read_jsonl(p)}
    assert sides == {"left", "right"}  # sides really are randomised across raters


def test_build_excludes_conflicts_until_adjudicated_and_validates(tmp_path):
    root = _bench(tmp_path)
    store = rater_app.Store(root)
    ids = [c["pair_id"] for c in store.cands]
    for i, pid in enumerate(ids):
        _rate(store, "alice", pid, 5 if i % 2 else 2, failure_reasons=[] if i % 2 else ["wrong_colour"])
        _rate(store, "bob", pid, 4 if i % 2 else 2, failure_reasons=[] if i % 2 else ["wrong_colour"])
    _rate(store, "carol", ids[1], 1)  # strong disagreement with alice/bob's 5/4
    store.submit("tag", "alice", {"garment_ref": store.cands[0]["garment_ref"], "material": "denim", "logo": True,
                                  "text": False, "print": False, "construction": ["pockets", "zipper"]})
    result = an.build(root)
    assert result["summary"]["conflicts"] == 1 and result["conflicts"][0]["pair_id"] == ids[1]
    assert result["summary"]["manifest_pairs"] == 5 and result["summary"]["unacceptable"] == 3
    an.append_jsonl(root / "adjudications.jsonl", {"pair_id": ids[1], "adjudicator_id": "lead", "acceptable": True,
                                                   "severity": "none"})
    result = an.build(root)
    assert result["summary"]["manifest_pairs"] == 6 and not result["conflicts"]
    an.write_manifest(result, root / "pairs.jsonl")
    pairs = load_pairs(root / "pairs.jsonl")  # full integrity: hashes, consent, lineage, leakage, duplicates
    tagged = next(p for p in pairs if p.garment_id == store.cands[0]["garment_ref"])
    assert tagged.material == "denim" and {"logo", "pockets", "zipper", "dark"} <= set(tagged.attributes)
    bad = next(p for p in pairs if p.pair_id == ids[0])
    assert bad.severity == "major" and bad.failure_types == ["COLOUR_CHANGED"] and len(bad.ratings) == 2
    assert next(p for p in pairs if p.pair_id == ids[1]).adjudication.reviewer_ids == ["alice", "bob", "carol",
                                                                                      "lead"]
    agree = result["agreement"]
    assert agree["pairs_multi_rated"] == 6 and agree["raters"] == 3 and agree["alpha_overall_identity"] is not None
    assert result["composition"]["untagged_garments"] == 2
    with pytest.raises(FileExistsError):
        an.write_manifest(result, root / "pairs.jsonl")


def test_build_needs_min_raters_and_rejects_ratings_for_unknown_pairs(tmp_path):
    root = _bench(tmp_path)
    store = rater_app.Store(root)
    _rate(store, "alice", store.cands[0]["pair_id"], 4)
    assert an.build(root, min_raters=2)["summary"] == {**an.build(root, min_raters=2)["summary"],
                                                       "manifest_pairs": 0, "below_min_raters": 1}
    an.append_jsonl(root / "ratings" / "alice.jsonl", {
        "pair_id": "f" * 16, "colour": 4, "material": 4, "construction": 4, "silhouette": 4, "overall_identity": 4,
        "realism": 4, "keep": True, "redo": False})
    with pytest.raises(ValueError, match="unknown pairs"):
        an.build(root)


def test_lineage_is_required_and_attempts_are_unique(tmp_path):
    row = _rated_pair(tmp_path, "p1", "g1", "validation")
    row.pop("lineage")
    with pytest.raises(ValueError, match="need lineage"):
        load_pairs(_write(tmp_path, [row]))
    a = _rated_pair(tmp_path, "p1", "g1", "validation")
    b = _rated_pair(tmp_path, "p2", "g1", "validation")
    b["lineage"]["attempt_ref"] = a["lineage"]["attempt_ref"]
    with pytest.raises(ValueError, match="Generation attempt used twice"):
        load_pairs(_write(tmp_path, [a, b]))


def test_http_server_serves_page_images_and_requires_token_off_localhost(tmp_path):
    root = _bench(tmp_path)
    with pytest.raises(ValueError):
        rater_app.serve(root, host="0.0.0.0", port=0)
    server = rater_app.serve(root, port=0, token="t0k")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(f"{base}/api/next?mode=rate&rater=a")
        assert err.value.code == 401
        page = urllib.request.urlopen(f"{base}/?token=t0k").read().decode()
        assert "SOURCE GARMENT" in page
        assert not any(w in page.lower() for w in ("score", "production_qa", "provider", "lineage"))
        item = json.loads(urllib.request.urlopen(f"{base}/api/next?mode=rate&rater=a&token=t0k").read())["item"]
        assert urllib.request.urlopen(f"{base}/img/{item['left']}?token=t0k").read()[:4] == b"\x89PNG"
        for bad in ("candidates.jsonl", "images/../candidates.jsonl", "ratings/a.jsonl"):
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(f"{base}/img/{bad}?token=t0k")
        body = json.dumps({"pair_id": item["id"], "colour": 5, "material": 5, "construction": 5, "silhouette": 5,
                           "overall_identity": 5, "realism": 5, "keep": True, "redo": False}).encode()
        req = urllib.request.Request(f"{base}/api/submit?mode=rate&rater=a&token=t0k", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        assert json.loads(urllib.request.urlopen(req).read()) == {"ok": True}
    finally:
        server.shutdown()


def test_evaluator_reports_keep_redo_dimension_matrix_and_failure_analysis(tmp_path, monkeypatch):
    import app.vision
    from scripts import evaluate_fidelity as ev

    monkeypatch.setattr(app.vision, "registry", fake_registry(enabled=("vision_openclip_enabled",)))
    rows = []
    for i in range(12):
        for split in ("development", "validation"):
            good = i % 3 != 0
            colour = (30 + 15 * i, 60, 150)
            rows.append(_rated_pair(tmp_path, f"{split}-{i}", f"{split}-g{i}", split, acceptable=good, colour=colour,
                                    out=colour if good else (200, 60, 30)))
    report = ev.evaluate_signals(_write(tmp_path, rows), ["current_qa", "openclip"], "validation")
    oc = report["components"]["openclip"]
    assert oc["auroc_keep"] == 1.0 and oc["auroc_redo"] == 1.0
    assert set(oc["by_dimension_spearman"]) >= {"colour", "overall_identity", "silhouette"}
    fa = oc["failure_analysis"]
    for side in ("severe_false_accepts", "false_rejects"):
        assert {"count", "by_failure_type", "by_reason", "by_flag", "pairs"} <= set(fa[side])
    assert set(report["combinations"]) <= {"qa+openclip", "qa+dinov2+openclip", "qa+siglip2", "qa+dinov2", "dinov2+siglip2",
                                           "qa+dinov2+siglip2", "qa+texture"}


# ---------------------------------------------------------------- DB: inventory + collect round trip
@aio
async def test_inventory_collect_rate_build_round_trip(client, tmp_path, monkeypatch):
    from scripts import benchmark_v1

    h = await signup(client, f"bench-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await new_shoot(client, h, g, n=2)
    ws = workspace_of(shoot["id"])
    with sync_session() as db:
        before = col.inventory(db)
    with sync_session() as db:
        db.execute(update(Workspace).where(Workspace.id == ws).values(ml_consent=True,
                                                                       consent_policy_version="2026-12-22"))
    with sync_session() as db:
        inv = col.inventory(db)
        mine = [c for c in col.candidates(db) if c.workspace_id == ws]
    assert inv["usable"] and inv["eligible_pairs"] >= before["eligible_pairs"] + 2
    assert len(mine) >= 2 and {c.outcome for c in mine} <= {"delivered", "needs_review", "kept", "discarded_qa"}
    assert all(c.garment_id == uuid.UUID(g["id"]) and c.provider == "mock" for c in mine)

    monkeypatch.setenv("BENCHMARK_ID_SALT", "test-salt-0123456789")
    root = tmp_path / "bench"
    benchmark_v1.cmd_collect(Namespace(dir=str(root), max_garments=500, per_garment=4))
    rows = an.read_jsonl(root / "candidates.jsonl")
    mine_rows = [r for r in rows if r["lineage"]["workspace_ref"] == col.opaque("test-salt-0123456789",
                                                                                "workspace", ws)]
    assert len(mine_rows) >= 2
    text = (root / "candidates.jsonl").read_text()
    assert str(ws) not in text and g["id"] not in text and not any(w in text for w in SECRET_WORDS)
    for r in mine_rows:
        for ref in ("source", "generated"):
            assert hashlib.sha256((root / r[ref]["path"]).read_bytes()).hexdigest() == r[ref]["sha256"]
    with pytest.raises(SystemExit):
        benchmark_v1.cmd_collect(Namespace(dir=str(root), max_garments=5, per_garment=4))  # never overwrites

    store = rater_app.Store(root)
    for r in rows:
        _rate(store, "alice", r["pair_id"], 4)
        _rate(store, "bob", r["pair_id"], 5)
    result = an.build(root, min_raters=2)
    an.write_manifest(result, root / "pairs.jsonl")
    pairs = load_pairs(root / "pairs.jsonl")
    assert len(pairs) == len(rows) and all(p.lineage.provider == "mock" for p in pairs)


@aio
async def test_workspaces_without_ml_consent_are_never_collected(client):
    h = await signup(client, f"noconsent-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await new_shoot(client, h, g, n=1)
    ws = workspace_of(shoot["id"])
    with sync_session() as db:
        assert not [c for c in col.candidates(db) if c.workspace_id == ws]
