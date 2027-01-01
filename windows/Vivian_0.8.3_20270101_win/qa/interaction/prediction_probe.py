"""B16 holdout: rank only. A hit is not evidence of a latency saving."""

from pathlib import Path
import sys
import json
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from native_app.interaction.predict import Predictor, Forecasts, EXAMPLES

POSITIVE = [
    "您好呀|晚上好啊|哈喽呀|嗨你好",
    "请帮我检查|麻烦核对结果|替我检查一下|请再看看这里",
    "现在暂停|请等一下|先等等|暂停一会",
    "多谢啦|真是谢谢你|感谢你啦|你辛苦了",
    "我们下次见|回头见吧|明天见呀|那就再见",
    "请继续说|接着说吧|接着讲吧|请恢复",
    "先听我讲|你听我说|我想说说",
    "刚才没听清楚|我听不到|声音太小了",
]
CONTROL = [
    "不要暂停|先别继续|不用检查|不要往下说|没让你恢复|别再见了|不要接着做|取消检查|我没说你好|禁止检查",
    "书架是蓝色|星期四|向量计算|测试环境|消息队列|窗口大小|这段历史|天空放晴了|我要去跑步|今天几号",
    "暂停按钮在哪|继续是什么意思|说的是你好|解释检查一下|明天见面吗|你听到什么|你好这个词|为什么等一下|好还是不好|如何恢复",
]


def main() -> None:
    scratch = ROOT / ".scratch/interaction"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        model = Predictor(Path(folder))

        def evaluate(name):
            ok = reject = waste = 0
            for i, group in enumerate(POSITIVE):
                for line in group.split("|"):
                    rows = model.rank(line)
                    ok += bool(rows and rows[0]["text"] == EXAMPLES[i][0])
                    waste += sum(r["text"] != EXAMPLES[i][0] for r in rows)
            for group in CONTROL:
                for line in group.split("|"):
                    rows = model.rank(line)
                    reject += not rows
                    waste += len(rows)
            print(json.dumps(dict(mode=name, correct=ok, abstain=reject, potential_waste=waste)))

        evaluate("rules")
        result = model.fit()
        model = Predictor(Path(folder))
        evaluate(result["id"])
        for j in range(20):
            q = Forecasts()
            row = q.add("voice:A:base", "测试。", 0.9, owner="turn")
            row = q.next(owner="turn")
            row.state = "ready"
            row.value = b"fixture"
            scope, text, owner = [
                ("voice:B:base", "测试。", "turn"),
                ("voice:A:next", "测试。", "turn"),
                ("voice:A:base", "测试。", "other"),
                ("voice:A:base", "测试！", "turn"),
                ("voice:A:base", "不同。", "turn"),
            ][j % 5]
            assert q.take(scope, text, owner=owner) is None
        print(json.dumps(dict(mismatch=20, adopted=0)))


if __name__ == "__main__":
    main()
