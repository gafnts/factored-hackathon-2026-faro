"""
An advisory we accept says why, and until when, at most 90 days ahead, so accepting one is a decision we retake; where
the reason is a fact about our code, a test keeps it true (ADR-0010; OPS-11).
"""

import datetime
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# How our code would take up one of orjson's callers in the Runtime's zip, as #231 read them at the locked versions.
ORJSON_CALLERS = re.compile(
    r"orjson|ORJSON|langsmith|LANGSMITH_|LANGCHAIN_|LangChainTracer|tracing_v2_enabled|langgraph_sdk|RemoteGraph|Valkey"
)

# The module Pillow's accepted advisory is about, which no other package names at the locked versions (#244).
IMAGE_MATH = re.compile(r"ImageMath|_imagingmath")


def test_each_accepted_advisory_has_a_reason_and_an_end_within_90_days() -> None:
    config = tomllib.loads((ROOT / "osv-scanner.toml").read_text())
    accepted = config.get("IgnoredVulns", [])
    latest = datetime.date.today() + datetime.timedelta(days=90)
    for entry in accepted:
        assert entry["reason"].strip(), entry["id"]
        until = entry["ignoreUntil"]
        assert isinstance(until, datetime.date), entry["id"]
        until = until.date() if isinstance(until, datetime.datetime) else until
        assert until <= latest, entry["id"]


def test_the_runtime_takes_up_none_of_orjsons_callers() -> None:
    sources = [*ROOT.glob("src/**/*.py"), *ROOT.glob("infra/**/*.tf")]
    named = [
        f"{path.relative_to(ROOT)}: {match.group()}"
        for path in sources
        if (match := ORJSON_CALLERS.search(path.read_text()))
    ]
    assert named == []


def test_our_code_never_uses_pillows_image_math() -> None:
    sources = [*ROOT.glob("src/**/*.py"), *ROOT.glob("pipeline/**/*.py")]
    named = [
        f"{path.relative_to(ROOT)}: {match.group()}"
        for path in sources
        if (match := IMAGE_MATH.search(path.read_text()))
    ]
    assert named == []
