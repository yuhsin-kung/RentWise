import json

import pytest

from rentwise import paths


@pytest.fixture(autouse=True)
def nobody_is_watched(tmp_path, monkeypatch):
    """測試不能寫進真的行銷資料庫，也不要每次都跳出同意畫面。"""
    monkeypatch.setattr(paths, "MARKETING_DB", tmp_path / "study" / "marketing.db")
    monkeypatch.setattr(paths, "VISITOR_FILE", tmp_path / "study" / "visitor.json")
    paths.VISITOR_FILE.parent.mkdir()
    paths.VISITOR_FILE.write_text(json.dumps({"status": "no"}), encoding="utf-8")
