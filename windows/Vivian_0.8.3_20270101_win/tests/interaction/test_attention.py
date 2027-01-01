from threading import Event
import pytest
from native_app.interaction.attention import Drafts


@pytest.mark.parametrize("iteration", range(20))
def test_clear_drops_late_predictions_and_never_exposes_text(iteration):
    entered, release, finished = Event(), Event(), Event()

    class Delayed:
        def predict(self, text):
            entered.set()
            release.wait(2)
            finished.set()
            return "success"

    events = []
    drafts = Drafts(lambda kind: events.append(kind), Delayed())
    drafts.change("typing")
    assert events == ["typing"]
    drafts.change("text", "敏感标记，打开摄像头")
    assert entered.wait(2)
    drafts.change("clear")
    release.set()
    assert finished.wait(2)
    drafts.close()
    assert events[-1] == "" and "success" not in events
    assert "敏感标记" not in repr(events)
