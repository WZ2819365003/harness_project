"""Public starter data must support all four routes and the documented demo."""
import json
from pathlib import Path

import pytest

from project_route import ROUTE_PROFILES, verify_profile_assets

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("route", ROUTE_PROFILES)
def test_no_reference_route_has_its_required_public_assets(route):
    assert verify_profile_assets({"方案路由": route, "范式": "B"}) == []


def test_prompt_snapshot_references_packaged_files():
    manifest = json.loads((ROOT / "prompts/manifest.json").read_text())
    for entry in manifest["files"]:
        assert (ROOT / entry["path"]).is_file(), entry["path"]
