#!/usr/bin/env python3
"""Print a surefire test summary for the seal build.

Surefire 2.16 (the version this project pins) prints no reason for JUnit
Assume/@Ignore skips, so this script parses the TEST-*.xml reports, totals
them per module, and for every skipped test reads the reason off the test
source (the @Ignore annotation or the assume* line, walking superclasses).
"""
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."

SRC_INDEX = {}
for path in glob.glob(os.path.join(ROOT, "*", "src", "test", "java", "**", "*.java"), recursive=True):
    rel = path.split(os.sep + "java" + os.sep, 1)[1]
    fqcn = rel[:-5].replace(os.sep, ".")
    SRC_INDEX.setdefault(fqcn, path)
    SRC_INDEX.setdefault(fqcn.rsplit(".", 1)[-1], path)


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def superclass(fqcn, text):
    m = re.search(r"class\s+\w+(?:<[^>]*>)?\s+extends\s+([\w.]+)", text)
    if not m:
        return None
    name = m.group(1)
    if "." in name:
        return name
    imp = re.search(r"import\s+([\w.]+\." + re.escape(name) + r")\s*;", text)
    if imp:
        return imp.group(1)
    pkg = fqcn.rsplit(".", 1)[0]
    return pkg + "." + name


def clean(line):
    return " ".join(line.strip().split())[:220]


def method_reason(text, method):
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not re.search(r"\b(void|public|protected)\b.*\b" + re.escape(method) + r"\s*\(", line):
            continue
        # annotations above the method
        for j in range(max(0, i - 6), i):
            if "@Ignore" in lines[j] and not lines[j].strip().startswith("//"):
                return clean(lines[j])
        # assume calls inside the method body (first 40 lines)
        for j in range(i, min(len(lines), i + 40)):
            s = lines[j].strip()
            if s.startswith("//"):
                continue
            if re.search(r"\bassume\w*\s*\(", s, re.I):
                return clean(s)
    return None


def class_reason(text):
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("//"):
            continue
        if s.startswith("@Ignore"):
            return clean(s)
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("//"):
            continue
        if re.search(r"\bassume\w*\s*\(", s, re.I):
            return clean(s)
    return None


def find_reason(fqcn, method, message):
    if message:
        return clean(message)
    seen = set()
    cur = fqcn
    while cur and cur not in seen:
        seen.add(cur)
        path = SRC_INDEX.get(cur) or SRC_INDEX.get(cur.rsplit(".", 1)[-1])
        if not path:
            break
        text = read(path)
        base_method = re.sub(r"\[.*\]$", "", method or "")
        if base_method:
            r = method_reason(text, base_method)
            if r:
                return "%s: %s" % (os.path.basename(path), r)
        r = class_reason(text)
        if r:
            return "%s: %s" % (os.path.basename(path), r)
        cur = superclass(cur, text)
    return "skipped by JUnit (Assume/Ignore in test source, no message reported by surefire 2.16)"


totals = {"tests": 0, "fail": 0, "err": 0, "skip": 0}
per_module = {}
skipped = []
failed = []
for report in sorted(glob.glob(os.path.join(ROOT, "**", "target", "surefire-reports", "TEST-*.xml"), recursive=True)):
    module = os.path.relpath(report, ROOT).split(os.sep)[0]
    try:
        suite = ET.parse(report).getroot()
    except ET.ParseError as exc:
        print("WARN unparsable report %s: %s" % (report, exc))
        continue
    m = per_module.setdefault(module, {"tests": 0, "fail": 0, "err": 0, "skip": 0})
    for tc in suite.iter("testcase"):
        cls = tc.get("classname") or suite.get("name") or ""
        name = tc.get("name") or ""
        m["tests"] += 1
        if tc.find("failure") is not None:
            m["fail"] += 1
            failed.append("%s#%s" % (cls, name))
        elif tc.find("error") is not None:
            m["err"] += 1
            failed.append("%s#%s" % (cls, name))
        elif tc.find("skipped") is not None:
            m["skip"] += 1
            msg = tc.find("skipped").get("message")
            skipped.append((cls, name, find_reason(cls, name, msg)))

print("=" * 72)
print("SEAL TEST SUMMARY (from surefire TEST-*.xml reports)")
print("=" * 72)
for module, m in sorted(per_module.items()):
    passed = m["tests"] - m["fail"] - m["err"] - m["skip"]
    for k in totals:
        totals[k] += m[k]
    print("%-28s tests=%5d passed=%5d failures=%d errors=%d skipped=%d"
          % (module, m["tests"], passed, m["fail"], m["err"], m["skip"]))
passed = totals["tests"] - totals["fail"] - totals["err"] - totals["skip"]
print("-" * 72)
print("TOTAL: tests run=%d, passed=%d, failures=%d, errors=%d, skipped=%d"
      % (totals["tests"], passed, totals["fail"], totals["err"], totals["skip"]))
if failed:
    print("FAILED TESTS:")
    for f in failed:
        print("  FAIL %s" % f)
if skipped:
    print("SKIPPED TESTS (%d) with reason:" % len(skipped))
    for cls, name, reason in skipped:
        print("  SKIP %s#%s -- %s" % (cls.rsplit(".", 1)[-1], name, reason))
print("=" * 72)
if totals["tests"] == 0 and not os.environ.get("SEAL_ALLOW_EMPTY"):
    print("ERROR: no surefire reports found")
    sys.exit(1)
