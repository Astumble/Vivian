import json
from vivian_agent.workbench.notes import NoteStore
from vivian_agent.workbench.zones import ZoneStore
from vivian_agent.workbench import contract

def test_initial_membership_is_one_audited_batch_per_zone(tmp_path):
    notes=NoteStore(tmp_path/'demo',limit=2048)
    ids=[notes.create(kind='chat',title=str(i))['meta']['id'] for i in range(12)]
    zones=ZoneStore(notes.root,tmp_path,notes)
    zones.ensure()
    assert set(zones.get(contract.DEFAULT_ZONE_ID)['members'])==set(ids)
    lines=zones.ledger_file.read_text('utf8').splitlines()
    assert sum(json.loads(x)['action']=='members-set' for x in lines)==1
    zones.ensure()
    assert lines==zones.ledger_file.read_text('utf8').splitlines()
    assert all(notes.read_meta(n)['zone_id']==contract.DEFAULT_ZONE_ID for n in ids)
