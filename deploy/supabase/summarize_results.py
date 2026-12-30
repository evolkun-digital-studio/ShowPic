"""Summarize module results without counting interrupted runs or duplicate reruns as passes."""
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET


def xml_counts(path):
    cases = ET.parse(path).getroot().findall(".//testcase")
    result = {"tests": len(cases), "failed": 0, "errors": 0, "skipped": 0, "passed": 0}
    for case in cases:
        key = next((key for tag, key in (("failure", "failed"), ("error", "errors"), ("skipped", "skipped"))
                    if case.find(tag) is not None), "passed")
        result[key] += 1
    return result


def total(rows):
    return {key: sum(row[key] for row in rows) for key in ("tests", "passed", "failed", "errors", "skipped")}


def main():
    repo = Path(__file__).resolve().parents[2]
    evidence = repo / "docs/evidence/supabase-2026-12-29"
    modules = {}
    interrupted = []
    for summary in (evidence / "legacy/summary.txt", evidence / "legacy/light.txt"):
        if not summary.exists():
            continue
        for line in summary.read_text(encoding="utf-8").splitlines():
            match = re.match(r"(tests/\S+) rc=(\d+) (.*)", line)
            if not match:
                continue
            name, code, detail = match.groups()
            if int(code):
                interrupted.append({"module": name, "exit": int(code), "detail": detail})
                continue
            counts = {key: int((re.search(r"(\d+) " + word, detail) or [None, 0])[1])
                      for key, word in (("passed", "passed"), ("failed", "failed"), ("errors", "error"), ("skipped", "skipped"))}
            if not sum(counts.values()):
                raise ValueError("Missing final pytest counts: " + line)
            modules[name] = {**counts, "tests": sum(counts.values()), "evidence": "legacy/" + Path(name).name + ".log"}
    modules["tests/test_supabase_regressions.py"] = {**xml_counts(evidence / "boundaries.xml"), "evidence": "boundaries.xml"}
    final = evidence / "default-final/summary.json"
    if final.exists():
        for row in json.loads(final.read_text()):
            if not all(key in row for key in ("passed", "failed", "errors", "skipped")):
                continue
            modules[row["module"]] = {**{key: row[key] for key in ("tests", "passed", "failed", "errors", "skipped")},
                                      "evidence": "default-final/" + Path(row["module"]).stem + ".xml"}
    modules["tests/test_style_library_private.py"] = {**xml_counts(evidence / "privacy.xml"), "evidence": "privacy.xml"}
    expected = {"tests/" + p.name for p in (repo / "backend/tests").glob("test_*.py")}
    functional = json.loads((evidence / "functional/summary.json").read_text())
    result = {
        "backend_default_modules": len(modules),
        "backend_default": total(list(modules.values())),
        "missing_modules": sorted(expected - modules.keys()),
        "functional_with_segmentation_stub": total(functional),
        "functional_modules": len(functional),
        "privacy_rerun": xml_counts(evidence / "privacy.xml"),
        "cleaner_service": xml_counts(evidence / "cleaner-service.xml"),
        "real_cleaner_api": xml_counts(evidence / "cleaner-runtime.xml"),
        "interrupted_legacy_runs": [{**row, "superseded": row["module"] in modules} for row in interrupted],
        "modules": dict(sorted(modules.items())),
    }
    result["all_unique_final"] = total([result["backend_default"], result["cleaner_service"], result["real_cleaner_api"]])
    (evidence / "regression-summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "modules"}, indent=2))
    return int(bool(result["missing_modules"]) or bool(result["backend_default"]["failed"]) or bool(result["backend_default"]["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
