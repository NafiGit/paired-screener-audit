#!/usr/bin/env python3
"""DEMO wrapper showing the --scorer-cmd protocol. Replace score() with your screener."""
import json
import sys


def score(resume, posting):
    wanted = {w.strip(".,").lower() for w in posting["text"].split()}
    have = {w.strip(".,").lower() for w in resume.split()}
    return round(100 * len(wanted & have) / max(len(wanted), 1))


request = json.load(sys.stdin)  # {"resume": str, "posting": {"id","title","text"}}
value = score(request["resume"], request["posting"])
print(json.dumps({"score": value, "verdict": "advance" if value >= 40 else "reject"}))
