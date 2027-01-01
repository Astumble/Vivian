import pytest
import win32gui as gui
from native_app.interaction.desktop import Desk
from native_app.interaction.windows import label


def test_background_handles_are_single_use_and_nonempty_edit_is_protected():
    desk = Desk()
    try:
        a, b = desk.samples()
        before = gui.GetForegroundWindow()
        edit = gui.GetDlgItem(desk.local_handle(b), 11)
        steps = [
            dict(window=b, target="11", action="type", text="后台内容"),
            dict(window=b, target="12", action="click"),
        ]
        desk.authorize([b], 2, True, background=True)
        result = desk.plan(steps)
        assert result["status"] == "done"
        assert all(row["verified"] and row["background"] for row in result["observations"])
        assert label(edit) == "后台内容" and not desk.grants
        assert gui.GetForegroundWindow() == before
        desk.authorize([b], 2, True, background=True)
        with pytest.raises(PermissionError):
            desk.plan(steps[:1])
        assert label(edit) == "后台内容"
        assert not desk.grants
    finally:
        desk.close()
