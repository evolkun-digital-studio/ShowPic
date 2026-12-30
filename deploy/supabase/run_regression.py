"""Run each test module in a fresh process and save complete logs plus JUnit results."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET


def main():
    assert os.environ.get("ENVIRONMENT") == "test"
    assert not os.environ.get("OPENAI_API_KEY")
    dest = Path("/results")
    dest.mkdir(exist_ok=True)
    summary = []
    selected = sys.argv[1:] or sorted(str(p) for p in Path("tests").glob("test_*.py"))
    for module in selected:
        name = Path(module).stem
        command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short",
                   "--junitxml=" + str(dest / (name + ".xml")), module]
        if os.environ.get("SYNTHETIC_SEGMENTATION") == "1":
            command[3:3] = ["-p", "regression_plugin"]
        t = time.monotonic()
        with (dest / (name + ".log")).open("w") as log:
            try:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1200)
                code = result.returncode
            except subprocess.TimeoutExpired:
                code = 124
        row = {"module": module, "exit": code, "seconds": round(time.monotonic()-t, 1)}
        xml = dest / (name + ".xml")
        if xml.exists():
            root = ET.parse(xml).getroot()
            cases = root.findall(".//testcase")
            row.update(tests=len(cases), failed=sum(c.find("failure") is not None for c in cases),
                       errors=sum(c.find("error") is not None for c in cases),
                       skipped=sum(c.find("skipped") is not None for c in cases))
            row["passed"] = row["tests"] - row["failed"] - row["errors"] - row["skipped"]
        summary.append(row)
        (dest / "summary.json").write_text(json.dumps(summary, indent=2))
        print(json.dumps(row), flush=True)
    print("ALLDONE", flush=True)
    return int(any(r["exit"] for r in summary))


if __name__ == "__main__":
    sys.exit(main())
