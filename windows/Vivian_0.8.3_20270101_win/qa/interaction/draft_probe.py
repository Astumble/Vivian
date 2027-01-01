"""Frozen independent scenarios. No access to workspace, memory, or chat history."""

import sys
import time
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]

CASES = {
    "question": "新密码在哪里改？|这一页如何导出|你能陪我复习吗|为什么树叶会变黄|从哪儿开始比较好|我应该选哪种尺寸|这次要排多久|邮局几点开门|图片怎么变模糊了|会影响进度吗|哪种颜色更合适|有其他办法没有|如何查看历史|可以先看样张吗|什么时候回来呀|三角形有几个角|这是什么意思|能再慢一点吗|我们要不要重来|是不是少了一页",
    "success": "成功了|我终于拿到了证书|总算赶上末班车|园子里开花啦|比赛赢了|已经全部修好|作业写完喽|信寄出去了|终于学会游泳了|我考过了|大家都同意啦|蛋糕做成了|目标达成|已经顺利交付|难题解决了|找到丢的钥匙了|完成最后一步|通过面试了|电影票抢到了|跑通啦",
    "concern": "今天很累|有些难过|好担心明天|这几天压力很大|感觉有点委屈|特别紧张|我怕自己赶不上|一直睡不好|真让人失望|我快忙不过来了|想家了|心里不太舒服|我很沮丧|太辛苦了|有点孤单|最近总是焦虑|我好慌|心情有点沉重|眼睛很酸|觉得很困扰",
    "negative": "并没有成功|别点那个|我不同意|还没有做好|不是这个文件|暂时不用|我没有拿到|这次没通过|不需要修改|请不要重登|我不这样认为|没能赶上|不是我说的那样|还没解决|不行啊|不能提前交付|我拒绝|没有收到|不打算去了|不能这么算",
    "quote": "他说成功了|她问什么时候到|原文是“我很好”|「你怎么了」|引用一句晚安|老师说要早起|台词是别走|书里写着天黑了|标题叫《山谷》|原话是我愿意|小明说他很累|“没有完成”|他问能不能改|引号里是再见|她说她很害怕|摘录一段旧信|屏幕上写着已完成|原句为明天见|日志显示失败|那句“别开门”",
    "neutral": "蓝色的杯子|我在整理资料|这是第一章|明天上午开会|有三张桌子|先看第二行|周末去公园|杭州的天气|项目计划|窗外有棵树|我在路上|今天星期四|横线下面有个圆|放到左边|一页白纸|下个路口右转|早上七点出门|继续读书|背景是淡绿色|我准备写封信",
}


def main() -> None:
    from native_app.interaction.attention import Intent, baseline

    classifier = Intent()
    for predict in (baseline, classifier.predict):
        table = {k: {c: 0 for c in CASES} for k in CASES}
        elapsed = []
        for key, data in CASES.items():
            assert len(data.split("|")) == 20
            for sentence in data.split("|"):
                start = time.monotonic()
                table[key][predict(sentence)] += 1
                elapsed.append(round((time.monotonic() - start) * 1000, 2))
        scores = [2 * table[k][k] / (20 + sum(r[k] for r in table.values())) for k in CASES]
        print(
            json.dumps(
                dict(
                    method=predict.__name__,
                    f1=sum(scores) / 6,
                    cold=elapsed[0],
                    p95=sorted(elapsed[1:])[113],
                    matrix=table,
                )
            )
        )


if __name__ == "__main__":
    main()
