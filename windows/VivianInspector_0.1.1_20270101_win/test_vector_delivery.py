import time
import unittest
from vector_packet import sanitize_vector

class Delivery(unittest.TestCase):
    def test_numbers_only_compatible_with_old_packets(self):
        v=dict(epoch=2,active=1,chats=[[1,1]],nodes=[[2,1,0,0,1,0,0,0]],state=4,point=[0,0,0],opid=3)
        data=dict(channel="vector",phase="snapshot",pid=17,run="0123456789ab",time=time.time(),seq=1,values=v)
        self.assertNotIn("delivery",sanitize_vector(data,17))
        d=dict(roots=2,routed=1,candidates=3,parts=[[2,24]])
        packet=dict(data,delivery=d)
        self.assertEqual(sanitize_vector(packet,17)["delivery"],d)
        for bad in [dict(text="private"),dict(parts=[[True,3]]),dict(parts=[[1,1000]]),
                    dict(parts=[]),dict(roots=13),dict(routed=-1),dict(parts=[[1,"private"]])]:
            self.assertIsNone(sanitize_vector(dict(data,delivery=dict(d,**bad)),17))
        self.assertIsNone(sanitize_vector(dict(packet,values=dict(v,state=3,nodes=[],point=[])),17))
        self.assertNotIn("delivery",v)
