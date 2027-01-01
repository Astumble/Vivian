import unittest,time
from vector_packet import sanitize_vector

class Scale(unittest.TestCase):
    def packet(self,chats,nodes):
        return dict(pid=71,channel="vector",phase="snapshot",run="0123456789ab",seq=1,time=time.time(),
            values=dict(epoch=2,active=1,state=0,opid=0,point=[],chats=[[i,50] for i in range(1,chats+1)],
                        nodes=[[j+1,1+j//50,0,1,0,0.1,-0.1,0.2] for j in range(nodes)]))
    def test_large_annual_frame(self):
        self.assertIsNotNone(sanitize_vector(self.packet(1001,1024),71))
        self.assertIsNotNone(sanitize_vector(self.packet(2048,1024),71))
        self.assertIsNone(sanitize_vector(self.packet(2049,1),71))
        self.assertIsNone(sanitize_vector(self.packet(1001,1025),71))
