"""Minimal blinded annotation server for the fidelity benchmark (stdlib only, no DB, no production API surface).

    python scripts/benchmark_v1.py serve --dir /private/bench-v1 [--port 8765]

Blinding by construction: the browser only ever receives an opaque pair id and two image URLs (opaque file names).
Lineage, QA scores, provider/model, outcome and other raters' answers live in files this server never sends. Each
rater gets their own deterministic order (sha256 of rater + id) to spread order effects. Listens on 127.0.0.1;
binding any other address requires --token, which every request must then carry.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pydantic import ValidationError

from app.ai.fidelity import annotation as an
from app.ai.fidelity.benchmark import FAILURE_REASONS

IMAGE_NAME = re.compile(r"^(images|pref_images)/[0-9a-f]{16}\.png$")
_lock = threading.Lock()


def order_key(rater: str, item_id: str) -> str:
    return hashlib.sha256(f"{rater}\0{item_id}".encode()).hexdigest()


def exclusive_on_left(rater: str, item_id: str) -> bool:
    return int(order_key(rater, "side:" + item_id)[0], 16) % 2 == 0


class Store:
    """Reads the benchmark directory; everything returned from here is safe to show a rater."""

    def __init__(self, root: Path):
        self.root = root
        self.cands = an.read_jsonl(root / "candidates.jsonl")
        garments = {}
        for c in self.cands:
            garments.setdefault(c["garment_ref"], c["source"]["path"])
        self.garments = garments
        self.prefs = an.read_jsonl(root / "prefs_items.jsonl")

    def _done(self, folder: str, rater: str, key: str) -> set[str]:
        return {r[key] for r in an.read_jsonl(self.root / folder / f"{rater}.jsonl")}

    def next_item(self, mode: str, rater: str) -> dict:
        if mode == "rate":
            done = self._done("ratings", rater, "pair_id")
            todo = sorted((c for c in self.cands if c["pair_id"] not in done),
                          key=lambda c: order_key(rater, c["pair_id"]))
            item = todo[0] if todo else None
            payload = item and {"id": item["pair_id"], "left": item["source"]["path"],
                                "right": item["generated"]["path"]}
            total = len(self.cands)
        elif mode == "tag":
            done = self._done("tags", rater, "garment_ref")
            todo = sorted((g for g in self.garments if g not in done), key=lambda g: order_key(rater, g))
            payload = todo and {"id": todo[0], "left": self.garments[todo[0]]}
            total = len(self.garments)
        elif mode == "pref":
            done = self._done("prefs", rater, "item_id")
            todo = sorted((p for p in self.prefs if p["item_id"] not in done),
                          key=lambda p: order_key(rater, p["item_id"]))
            item = todo[0] if todo else None
            if item:
                left, right = ((item["exclusive"], item["raw"]) if exclusive_on_left(rater, item["item_id"])
                               else (item["raw"], item["exclusive"]))
                payload = {"id": item["item_id"], "left": left, "right": right}
            else:
                payload = None
            total = len(self.prefs)
        else:
            raise ValueError("unknown mode")
        return {"item": payload or None, "done": total - len(todo), "total": total}

    def submit(self, mode: str, rater: str, body: dict) -> None:
        if mode == "rate":
            data = an.RatingInput.model_validate(body)
            if data.pair_id not in {c["pair_id"] for c in self.cands}:
                raise ValueError("unknown pair")
            data.to_rating(rater)  # full Rating validation (keep and redo cannot both be yes)
            row, folder = {**data.model_dump(), "rater_id": rater, "submitted_at": an.now()}, "ratings"
        elif mode == "tag":
            data = an.TagInput.model_validate(body)
            if data.garment_ref not in self.garments:
                raise ValueError("unknown garment")
            row, folder = {**data.model_dump(), "rater_id": rater, "submitted_at": an.now()}, "tags"
        elif mode == "pref":
            data = an.PrefInput.model_validate(body)
            if data.item_id not in {p["item_id"] for p in self.prefs}:
                raise ValueError("unknown item")
            left_is_excl = exclusive_on_left(rater, data.item_id)
            preferred = ("same" if data.choice == "same"
                         else "exclusive" if (data.choice == "left") == left_is_excl else "raw")
            row = {"item_id": data.item_id, "preferred": preferred, "exclusive_side": "left" if left_is_excl
                   else "right", "rater_id": rater, "submitted_at": an.now()}
            folder = "prefs"
        else:
            raise ValueError("unknown mode")
        with _lock:
            an.append_jsonl(self.root / folder / f"{rater}.jsonl", row)


def make_handler(store: Store, token: str | None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # no request logging: URLs carry rater ids
            pass

        def _authorised(self, query) -> bool:
            if not token:
                return True
            given = self.headers.get("X-Token") or (query.get("token") or [""])[0]
            return hmac.compare_digest(given, token)

        def _send(self, status, body: bytes, ctype="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; "
                                                        "script-src 'unsafe-inline'; img-src 'self'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, obj):
            self._send(status, json.dumps(obj).encode())

        def do_GET(self):  # noqa: N802
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if not self._authorised(query):
                return self._json(HTTPStatus.UNAUTHORIZED, {"error": "token required"})
            if url.path == "/":
                return self._send(HTTPStatus.OK, PAGE.encode(), "text/html; charset=utf-8")
            if url.path == "/api/next":
                try:
                    rater = an.check_rater((query.get("rater") or [""])[0])
                    return self._json(HTTPStatus.OK, store.next_item((query.get("mode") or ["rate"])[0], rater))
                except ValueError as exc:
                    return self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            if url.path.startswith("/img/"):
                name = url.path[5:]
                path = store.root / name
                if not IMAGE_NAME.match(name) or not path.is_file():
                    return self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return self._send(HTTPStatus.OK, path.read_bytes(), "image/png")
            return self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if not self._authorised(query):
                return self._json(HTTPStatus.UNAUTHORIZED, {"error": "token required"})
            if url.path != "/api/submit":
                return self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > 10_000:
                    raise ValueError("body too large")
                body = json.loads(self.rfile.read(length) or b"{}")
                rater = an.check_rater((query.get("rater") or [""])[0])
                store.submit((query.get("mode") or ["rate"])[0], rater, body)
            except (ValueError, ValidationError) as exc:
                return self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)[:500]})
            return self._json(HTTPStatus.OK, {"ok": True})

    return Handler


def serve(root: Path, host: str = "127.0.0.1", port: int = 8765, token: str | None = None) -> ThreadingHTTPServer:
    if host not in ("127.0.0.1", "localhost") and not token:
        raise ValueError("binding beyond localhost requires --token")
    return ThreadingHTTPServer((host, port), make_handler(Store(root), token))


_REASONS = "".join(f'<label><input type="checkbox" name="reason" value="{r}"> {r.replace("_", " ")}</label>'
                   for r in FAILURE_REASONS)
_MATERIALS = "".join(f'<option value="{m}">{m}</option>' for m in an.MATERIALS)
_CONSTRUCTION = "".join(f'<label><input type="checkbox" name="construction" value="{c}"> {c.replace("_", " ")}'
                        "</label>" for c in an.CONSTRUCTION)


def _scale(name: str, label: str, na: bool = False) -> str:
    opts = "".join(f'<label><input type="radio" name="{name}" value="{v}"> {v}</label>' for v in range(1, 6))
    if na:
        opts += f'<label><input type="radio" name="{name}" value="na"> N/A</label>'
    return f'<div class="row"><span>{label}</span>{opts}</div>'


PAGE = f"""<!doctype html><html><head><meta charset="utf-8"><title>ShowPic fidelity rating</title>
<style>
body{{font:14px system-ui,sans-serif;margin:0;background:#f4f4f2;color:#111}}
header{{padding:8px 16px;background:#111;color:#fff;display:flex;gap:16px;align-items:center}}
main{{display:grid;grid-template-columns:1fr 1fr 360px;gap:12px;padding:12px;height:calc(100vh - 60px)}}
figure{{margin:0;background:#fff;display:flex;flex-direction:column;min-height:0}}
figure img{{flex:1;min-height:0;object-fit:contain;width:100%}} figcaption{{padding:4px 8px;font-weight:600}}
form{{background:#fff;padding:10px;overflow:auto}} .row{{display:flex;gap:6px;align-items:center;margin:5px 0}}
.row span{{width:130px}} label{{white-space:nowrap}} .reasons label{{display:inline-block;width:48%}}
button{{padding:8px 16px;font-size:15px;margin-top:8px}} .hidden{{display:none}}
</style></head><body>
<header><b>ShowPic garment fidelity</b>
<select id="mode"><option value="rate">Rate pairs</option><option value="tag">Tag garments</option>
<option value="pref">Finish preference</option></select>
<span>Rater <input id="rater" size="10" placeholder="your id"></span><span id="progress"></span></header>
<main><figure><figcaption id="lcap">SOURCE GARMENT</figcaption><img id="left" alt=""></figure>
<figure id="rfig"><figcaption id="rcap">GENERATED RESULT</figcaption><img id="right" alt=""></figure>
<form id="f">
<div id="rate">
<p>Judge only whether this is <b>the same physical garment</b>. Ignore pose, model and background unless they hide
the garment. 5 = identical, 1 = a different garment.</p>
{_scale("colour", "Colour")}{_scale("logo", "Logo", True)}{_scale("print", "Print", True)}
{_scale("material", "Material / texture")}{_scale("construction", "Construction / detail")}
{_scale("silhouette", "Silhouette / fit")}{_scale("overall_identity", "<b>Overall identity</b>")}
{_scale("realism", "Photo realism")}
<div class="row"><span>KEEP</span><label><input type="radio" name="keep" value="1"> yes</label>
<label><input type="radio" name="keep" value="0"> no</label></div>
<div class="row"><span>REDO</span><label><input type="radio" name="redo" value="1"> yes</label>
<label><input type="radio" name="redo" value="0"> no</label></div>
<div class="reasons"><p>Failure reasons (optional)</p>{_REASONS}</div></div>
<div id="tag" class="hidden"><p>Describe the garment (once per garment).</p>
<div class="row"><span>Material</span><select name="tag_material">{_MATERIALS}</select></div>
<div class="row"><label><input type="checkbox" name="tag_logo"> logo</label><label><input type="checkbox" name="tag_text">
 text</label><label><input type="checkbox" name="tag_print"> print / pattern</label></div>
<div class="reasons">{_CONSTRUCTION}</div></div>
<div id="pref" class="hidden"><p>Which finished photo would you rather post? Judge the look; both show the same
garment.</p><div class="row"><label><input type="radio" name="choice" value="left"> left</label>
<label><input type="radio" name="choice" value="right"> right</label>
<label><input type="radio" name="choice" value="same"> no preference</label></div></div>
<button>Save &amp; next</button> <span id="msg"></span></form></main>
<script>
const $=s=>document.querySelector(s), tok=new URLSearchParams(location.search).get("token")||"";
let cur=null;
$("#rater").value=localStorage.getItem("rater")||"";
function q(){{return `mode=${{$("#mode").value}}&rater=${{encodeURIComponent($("#rater").value)}}`+(tok?`&token=${{tok}}`:"")}}
function img(p){{return p?`/img/${{p}}`+(tok?`?token=${{tok}}`:""):""}}
async function next(){{
  const m=$("#mode").value; ["rate","tag","pref"].forEach(x=>$("#"+x).classList.toggle("hidden",x!==m));
  $("#rfig").classList.toggle("hidden",m==="tag");
  $("#lcap").textContent=m==="pref"?"LEFT":"SOURCE GARMENT"; $("#rcap").textContent=m==="pref"?"RIGHT":"GENERATED RESULT";
  if(!$("#rater").value){{$("#msg").textContent="enter your rater id";return}}
  localStorage.setItem("rater",$("#rater").value);
  const r=await fetch("/api/next?"+q()); const d=await r.json();
  if(!r.ok){{$("#msg").textContent=d.error;return}}
  $("#progress").textContent=`${{d.done}} / ${{d.total}}`; cur=d.item; $("#f").reset();
  if(!cur){{$("#msg").textContent="all done, thank you";$("#left").src="";$("#right").src="";return}}
  $("#left").src=img(cur.left); $("#right").src=img(cur.right||""); $("#msg").textContent="";
}}
function val(n){{const e=$(`#f [name=${{n}}]:checked`);return e?e.value:null}}
$("#f").onsubmit=async e=>{{e.preventDefault(); if(!cur)return; const m=$("#mode").value; let b;
  if(m==="rate"){{b={{pair_id:cur.id,failure_reasons:[...document.querySelectorAll("[name=reason]:checked")].map(x=>x.value)}};
    for(const k of ["colour","logo","print","material","construction","silhouette","overall_identity","realism"]){{
      const v=val(k); if(v===null){{$("#msg").textContent="rate "+k;return}} b[k]=v==="na"?null:+v}}
    for(const k of ["keep","redo"]){{const v=val(k); if(v===null){{$("#msg").textContent="answer "+k;return}} b[k]=v==="1"}}
  }} else if(m==="tag"){{b={{garment_ref:cur.id,material:$("[name=tag_material]").value,logo:$("[name=tag_logo]").checked,
    text:$("[name=tag_text]").checked,print:$("[name=tag_print]").checked,
    construction:[...document.querySelectorAll("[name=construction]:checked")].map(x=>x.value)}};
  }} else {{const v=val("choice"); if(!v){{$("#msg").textContent="choose";return}} b={{item_id:cur.id,choice:v}}}}
  const r=await fetch("/api/submit?"+q(),{{method:"POST",headers:{{"Content-Type":"application/json"}},body:JSON.stringify(b)}});
  if(!r.ok){{$("#msg").textContent=(await r.json()).error;return}} next();
}};
$("#mode").onchange=next; $("#rater").onchange=next; next();
</script></body></html>"""
