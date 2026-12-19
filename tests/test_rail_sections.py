import pytest

from vivian_agent.infrastructure.storage import JsonRepository, MemoryRepository, SQLiteRepository
from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench.records import Records
from vivian_agent.workbench.sidebar_state import preferences, save


@pytest.mark.parametrize("backend", ["json", "sqlite", "memory"])
def test_sections_preserve_other_settings(tmp_path, backend):
    repo = {"json": lambda: JsonRepository(tmp_path), "memory": MemoryRepository,
            "sqlite": lambda: SQLiteRepository(tmp_path, create=True)}[backend]()
    records = Records(tmp_path, repo)
    save(tmp_path, {"rail": 110}, records)
    first = save(tmp_path, {"addSection": "  草稿  "}, records)["sections"][0]
    assert first["name"] == "草稿" and first["id"].startswith("section-")
    save(tmp_path, {"addSection": "第二页"}, records)
    save(tmp_path, {"tree": 221, "sections": []}, records)
    current = preferences(tmp_path, records=Records(tmp_path, repo))
    assert current["rail"] == 110 and current["tree"] == 221
    assert len(current["sections"]) == 2 and current["sections"][0] == first
    for bad in ({"addSection": "草稿"}, {"removeSection": "notes"}, {"removeSection": "interaction"},
                {"addSection": "交互"}, {"addSection": ""}, {"addSection": "a" * 25},
                {"addSection": "A", "removeSection": first["id"]}):
        with pytest.raises(WorkbenchError):
            save(tmp_path, bad, records)
    assert current == preferences(tmp_path, records=records)
    deleted = save(tmp_path, {"removeSection": first["id"]}, records)
    assert deleted["sections"] == current["sections"][1:]
    second = deleted["sections"][0]["id"]
    assert save(tmp_path, {"removeSection": second}, records) == {"rail": 110, "tree": 221}
