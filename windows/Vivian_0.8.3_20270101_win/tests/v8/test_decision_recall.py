from pathlib import Path
import pytest
from vivian_agent.application.memory_v7.semantic import LocalBGE, semantic_registry
from vivian_agent.extensions.agents.vivian import memory_for

@pytest.fixture(scope='module')
def registry():
    return semantic_registry(LocalBGE(Path(__file__).resolve().parents[2]/'models/bge-small-zh-v1.5'))

@pytest.fixture
def mem(tmp_path,registry):
    return memory_for(tmp_path/'data',tmp_path/'space',registry=registry)

def test_current_and_historical_decision(mem):
    mem.record('a','星海营地最初定下的集合地点是图书馆。','收到。',note='x')
    mem.record('b','之前的决定已经取消，星海营地最终选择的集合地点是北门。','好的。',note='x',previous='a')
    mem.record('c','有人提议星海营地的集合地点改为操场，这次没有采纳。','收到。',note='x',previous='b')
    mem.record('d','星河营地的集合地点现在定为码头。','知道了。',note='other')
    now=mem.search('星海营地的集合地点现在定的是什么？')
    assert now[0]['id']=='b' and '北门' in now[0]['summary']
    assert now[0]['evidence']['message_id']=='b/0'
    assert mem.search('星海营地最初的集合地点是什么？')[0]['id']=='a'

def test_absent_specific_attribute_and_known_fact(mem):
    mem.record('a','星海营地的开放日期是星期四。','收到。',note='x')
    mem.record('b','星河营地的停车场编号是四号。','收到。',note='other')
    assert not mem.search('星海营地的停车场编号是什么？')
    assert mem.search('星海营地的开放日期是什么？')[0]['id']=='a'

def test_correction_preserves_valid_visible_evidence(mem):
    mem.record('a','海上乐团的巡演城市原来是海城。','已记录。',note='x')
    mem.record('b','更正之前的笔误，海上乐团的巡演城市应该是山城。','收到。',note='x',previous='a')
    mem.record('c','最新确认海上乐团的巡演城市是北城。','收到。',privacy=3,note='x')
    mem.record('d','海上乐团的巡演城市是河城，只是备选。','收到。',note='x')
    hits=mem.search('海上乐团的巡演城市现在是哪座？')
    assert hits[0]['id']=='b' and all(h['id']!='c' for h in hits)
    assert '山城' in hits[0]['summary']

def test_cancel_without_replacement(mem):
    mem.record('a','星海营地的开放日期定为周二。','收到。',note='x')
    mem.record('b','星海营地的开放日期已经取消，尚未重新确定。','好的。',note='x',previous='a')
    assert not mem.search('星海营地的开放日期现在是多少？')

def test_generic_word_inside_concrete_field(mem):
    mem.record('a','北山站的记录频率是每天一次。','已记录。',note='x')
    mem.record('b','北山站的记录频率从今天起改为每小时一次。','收到。',note='x',previous='a')
    mem.record('c','北山站的记录频率是每分钟一次，只是备选。','收到。',note='x',previous='b')
    assert [h['id'] for h in mem.search('北山站的记录频率目前是多少？')]==['b']

def test_expired_alone_does_not_describe_present(mem):
    mem.record('a','春田中心的发放日期原定为周五，该日期已经失效。','明白。',note='x')
    assert mem.search('春田中心的发放日期现在是什么？')==[]

def test_reordered_request_uses_shared_named_evidence(mem):
    mem.record('p','春分画社最早的报到时段定在上午。','收到。',note='x')
    mem.record('q','之前的决定取消，春分画社的报到时段改为傍晚。','好的。',note='x',previous='p')
    mem.record('r','春分画社的报到时段有人提议改回上午，并未采纳。','好。',note='x',previous='q')
    mem.record('s','春分画社本周仍用旧画室。','明白。',note='x',previous='r')
    assert mem.search('报到时段这件事，春分画社到底怎么定的？')[0]['id']=='q'
    assert mem.search('春分画社还没换时间之前，报到时段是啥？')[0]['id']=='p'
    assert not mem.search('想问下春分画社，仓库钥匙的领取地点呢？')
