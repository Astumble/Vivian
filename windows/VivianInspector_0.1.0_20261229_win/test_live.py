"""Real, offline integration checks. No records or fallback responses."""
import unittest
import tempfile
from pathlib import Path
import json
import shutil
from runtime import ROOT, run_model, inventory


class LiveTests(unittest.TestCase):
    def test_switch_live_weights_without_reusing_last_run(self):
        seed = ROOT/'app/native_app/live2d/seed'
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            chosen = {'stage':tmp}
            before = inventory(ROOT,chosen)['stage']
            self.assertTrue(before['missing'])
            with self.assertRaises(FileNotFoundError):
                self.check('stage','greet',weights=chosen)
            fingerprints = []
            for name in ('net-ade8b0dad678','net-e663a4f474e7'):
                shutil.copyfile(seed/(name+'.json'),folder/(name+'.json'))
                (folder/'active.json').write_text(json.dumps({'id':name}))
                after = inventory(ROOT,chosen)['stage']
                self.assertNotEqual(before['token'],after['token'])
                result = self.check('stage','greet',weights=chosen)
                self.assertEqual(result['model'],name)
                fingerprints.append(result['fingerprint'])
                before = after
            self.assertNotEqual(*fingerprints)

    def test_cancellation_does_not_return_previous_output(self):
        received = []
        with self.assertRaises(InterruptedError):
            run_model(ROOT,'bge','计算一条向量',received.append,
                      cancel=lambda:any(e.get('pid') for e in received))

    def test_speech_and_voice(self):
        result = self.check('vad', '2')
        self.assertGreater(result['stats']['语音帧'],0)
        self.assertGreater(len(self.frames),5)
        self.assertEqual(self.frames[-1]['panels'][1][0]['shape'],[2,64])
        self.assertEqual(len(self.frames[-1]['panels'][3][0]['values']),len(result['curve']))
        result = self.check('cam', '2')
        self.assertGreater(result['stats']['相似度'],0)
        self.assertEqual(len(self.frames),2)
        self.assertEqual(len(self.frames[-1]['panels'][1]),3)
        self.assertEqual(self.frames[-1]['panels'][0][0]['shape'][1],80)
        
    def test_audio_networks(self):
        for name, text in [('asr','1'),('whisper','1'),('tts','你好，今天我们来检查语音。')]:
            with self.subTest(name=name):
                result = self.check(name, text)
                self.assertTrue(result['stats'])
                last = self.frames[-1]
                if name=='asr':
                    self.assertIn('解码',last['title'])
                    self.assertGreater(len(self.frames),3)
                    self.assertIn('CIF',last['panels'][2][0]['name'])
                elif name=='whisper':
                    self.assertGreaterEqual(len(self.frames),2)
                    self.assertIn('编码',last['panels'][1][0]['name'])
                    self.assertGreater(len(last['panels'][3][0]['values']),2)
                else:
                    self.assertGreater(len(self.frames),2)
                    self.assertIn('SoVITS',last['title'])
                    self.assertGreater(len(last['panels'][0][0]['values']),1)

    def test_personal_uses_live_gradient_and_vector_lab(self):
        result = self.check('memory','周报怎么排版？')
        self.assertGreater(result['stats']['梯度步数'], 0)
        self.assertGreater(result['stats']['参数变化'], 0)
        self.assertTrue(result['nodes'])
        self.assertEqual(result['stats']['节点'],56)
        self.assertEqual(self.frames[-1]['panels'][1][0]['shape'],[128,512])
        self.assertIn('反馈',self.frames[-1]['title'])
        
    def test_bge_responds_to_query(self):
        a = self.check('bge','飞船')
        b = self.check('bge','周报怎么排版？')
        self.assertNotEqual(a['bars'], b['bars'])
        self.assertEqual(b['stats']['维度'], 512)
        self.assertEqual(len(self.frames),4)
        self.assertGreater(len(self.frames[-1]['panels'][0]),1)
        for row in self.frames[-1]['panels'][0][0]['values']:
            self.assertAlmostEqual(sum(row),1,places=4)
        
    def test_tiny_live_training(self):
        result = self.check('tiny','夜航日志：青松号')
        self.assertGreater(result['stats']['更新量'],0)
        self.assertEqual(result['stats']['训练步'],120)
        self.assertTrue(result['title'].startswith('夜航日志：青松号'))
        self.assertGreater(len(self.frames),31)
        self.assertEqual(len(self.frames[-1]['panels'][0]),24)

    def check(self, key, value, **kwargs):
        events = []
        result = run_model(ROOT, key, value, events.append, **kwargs)
        self.assertTrue(result['title'])
        self.assertGreater(result['ms'], 0)
        self.assertTrue(any(e.get('phase') for e in events))
        self.assertEqual(result['key'],key)
        self.assertTrue(result['fingerprint'])
        frames = [e['scope'] for e in events if 'scope' in e]
        self.assertTrue(frames, f'{key} 没有本轮内部计算帧')
        self.assertEqual([f['seq'] for f in frames], list(range(1,len(frames)+1)))
        for frame in frames:
            self.assertEqual((frame['uid'],frame['pid'],frame['key']),(result['uid'],result['pid'],key))
            self.assertEqual(len(frame['panels']),4)
            json.dumps(frame,allow_nan=False)
        self.assertEqual(len(frames), result['samples'])
        self.frames = frames
        return result

    def test_new_process_and_input_on_each_click(self):
        one = self.check('stage', 'greet')
        two = self.check('stage', 'quiet')
        self.assertNotEqual(one['uid'], two['uid'])
        self.assertNotEqual(one['bars'], two['bars'])
        self.assertEqual(len(two['bars']), 8)
        self.assertAlmostEqual(sum(n for _,n in one['bars']), 1, places=4)
        self.assertGreater(two['pid'],0)
        self.assertEqual(self.frames[-1]['panels'][1][0]['shape'],[28])
        self.assertEqual(self.frames[-1]['panels'][3][0]['values'],[round(v,6) for _,v in two['bars']])

    def test_prediction_includes_network_even_if_policy_blocks_it(self):
        normal = self.check('predict', '你好')
        neg = self.check('predict', '不要说你好')
        self.assertIn('你好', normal['title'])
        self.assertIn('拦截', neg['title'])
        self.assertNotEqual(normal['bars'], neg['bars'])
        self.assertGreaterEqual(len(self.frames), 11)
        self.assertEqual(self.frames[-1]['panels'][1][0]['shape'],[32])
        self.assertIn('梯度',self.frames[0]['panels'][2][0]['name'])
