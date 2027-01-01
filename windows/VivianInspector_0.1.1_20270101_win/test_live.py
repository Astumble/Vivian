"""Real, offline integration checks. No records or fallback responses."""
import unittest
import math
from contextlib import contextmanager
from unittest.mock import patch
import tempfile
from pathlib import Path
import json
import shutil
import base64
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
        self.assertEqual(self.frames[-1]['metrics']['音频'],'测试音')
        selected = self.frames[-1]['panels'][3][0]['values']
        self.check('cam','3')
        self.assertNotEqual(selected,self.frames[-1]['panels'][3][0]['values'])
        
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
        content = '周报怎么排版？\n周报可以按日期排版。\n周报建议按项目分类。\n排版时可以增加图片。'
        result = self.check('memory',content)
        self.assertGreater(result['stats']['梯度步数'], 0)
        self.assertGreater(result['stats']['参数变化'], 0)
        self.assertTrue(result['nodes'])
        self.assertEqual(result['stats']['节点'],3)
        self.assertEqual({item['title'] for item in result['nodes']},set(content.splitlines()[1:]))
        self.assertEqual(self.frames[-1]['panels'][1][0]['shape'],[128,512])
        self.assertIn('反馈',self.frames[-1]['title'])
        weak = self.check('memory','数据曲线\n数据变化\n图像显示')
        self.assertEqual(len(weak['bars']),2)
        self.assertGreater(weak['stats']['参数变化'],0)
        
    def test_bge_responds_to_query(self):
        candidates = '\n周报怎么排版？\n飞船'
        a = self.check('bge','飞船'+candidates)
        b = self.check('bge','周报怎么排版？'+candidates)
        self.assertNotEqual(a['bars'], b['bars'])
        self.assertEqual(a['title'],'飞船')
        self.assertEqual(b['title'],'周报怎么排版？')
        self.assertEqual(b['stats']['候选'],2)
        self.assertEqual(b['stats']['维度'], 512)
        self.assertEqual(len(self.frames),4)
        self.assertGreater(len(self.frames[-1]['panels'][0]),1)
        for row in self.frames[-1]['panels'][0][0]['values']:
            self.assertAlmostEqual(sum(row),1,places=4)
        
    def test_tiny_live_training(self):
        text = '春雨浇灌田野。春雨滋润花园。阳光温暖田野。'
        result = self.check('tiny',text)
        self.assertGreater(result['stats']['更新量'],0)
        self.assertEqual(result['stats']['训练步'],120)
        self.assertTrue(result['title'].startswith(text))
        self.assertLessEqual(set(result['title']),set(text))
        self.assertEqual(self.frames[0]['panels'][0][0]['labels'],list(text))
        self.assertIn('逐层梯度',[p['name'] for p in self.frames[-1]['panels'][2]])
        self.assertEqual(len(self.frames[-1]['panels'][2][-1]['values']),6)
        self.assertGreater(max(self.frames[-1]['panels'][2][-1]['values']),0)
        self.assertNotEqual(self.frames[0]['panels'][0][0]['values'],
                            self.frames[30]['panels'][0][0]['values'])
        self.assertGreater(len(self.frames),31)
        self.assertEqual(len(self.frames[-1]['panels'][0]),24)

    def test_scene_input_uses_policy_and_actual_network(self):
        greet = self.check('stage','你好')
        quiet = self.check('stage','请安静')
        self.assertNotEqual(greet['bars'],quiet['bars'])
        self.assertEqual(quiet['stats']['场景'],'quiet')
        self.assertEqual(quiet['stats']['策略动作'],'still')

    def test_stage_measured_scores_match_the_one_classification_frame(self):
        for query in ("greet", "quiet"):
            with self.subTest(query=query):
                result = self.check('stage', query)
                frames = [f for f in self.frames if f["panels"][1][0]["shape"] == [28]]
                self.assertEqual(len(frames), 1)
                panels = frames[0]["panels"]
                raw = panels[1][1]["values"]
                self.assertEqual(len(raw), 11)
                self.assertEqual(len(panels[3][1]["values"]), 3)
                exps = [math.exp(z-max(raw[:8])) for z in raw[:8]]
                self.assertEqual(len(result["bars"]), 8)
                for score, (_, shown) in zip(exps, result["bars"]):
                    self.assertAlmostEqual(score / sum(exps), shown, delta=2e-6)
                for z, shown in zip(raw[8:], panels[3][1]["values"]):
                    self.assertAlmostEqual(1/(1+math.exp(-z)), shown, delta=2e-6)

    def test_no_implicit_training_or_index_samples(self):
        for model in ('bge','memory'):
            with self.subTest(model=model), self.assertRaisesRegex(RuntimeError,'候选'):
                run_model(ROOT,model,'没有候选的查询',lambda e: None)
        with self.assertRaisesRegex(RuntimeError,'语料'):
            run_model(ROOT,'tiny','啊啊啊',lambda e: None)

    def test_explicit_wav(self):
        sample = ROOT/'reports/gsv_training/samples/fixture-02.wav'
        data = base64.b64encode(sample.read_bytes()).decode()
        for key in ('cam','vad','asr','whisper'):
            with self.subTest(model=key):
                result = self.check(key,'本次选定 WAV',audio_b64=data)
                self.assertEqual(result['stats']['测试片段'],'本次选定 WAV')
                self.assertNotIn(data[:60],json.dumps([result,self.frames]))
        with self.assertRaisesRegex(RuntimeError,'WAV'):
            run_model(ROOT,'vad','本次选定 WAV',lambda e: None,audio_b64='AA==')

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
        original, written = tempfile.TemporaryDirectory, []
        @contextmanager
        def inspect_job(*args,**kwargs):
            with original(*args,**kwargs) as temporary:
                yield temporary
                written.extend(path.suffix for path in Path(temporary).rglob('*') if path.is_file())
        with patch('runtime.tempfile.TemporaryDirectory',inspect_job):
            normal = self.check('predict', '你好')
        self.assertEqual(written,[])
        neg = self.check('predict', '不要说你好')
        self.assertIn('你好', normal['title'])
        self.assertIn('拦截', neg['title'])
        self.assertNotEqual(normal['bars'], neg['bars'])
        self.assertGreaterEqual(len(self.frames), 11)
        self.assertEqual(self.frames[-1]['panels'][1][0]['shape'],[32])
        self.assertIn('梯度',self.frames[0]['panels'][2][0]['name'])
