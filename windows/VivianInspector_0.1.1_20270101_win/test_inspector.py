import hashlib
import tempfile
import unittest
from pathlib import Path
from inspector import Library


class InspectorTest(unittest.TestCase):
    def test_paired_move_keeps_modified_lines_and_requires_both_snapshot_hashes(self):
        import json
        src = self.write("entry.py", "title = 1\nrun()\n")
        one = self.book.capture(self.source)
        old_hash = hashlib.sha256(src.read_bytes()).hexdigest()
        src.rename(self.source / "moved.py")
        dst = self.write("moved.py", "title = 2\nrun()\n")
        two = self.book.capture(self.source)
        entry = dict(original="entry.py", current="moved.py", old_sha256=old_hash,
                     new_sha256=hashlib.sha256(dst.read_bytes()).hexdigest())
        config = self.home / 'moves.json'
        config.write_text(json.dumps([entry]), 'utf8')
        book = Library(self.db)
        row, = book.compare(one, two)['rows']
        self.assertEqual((row['status'], row['fromPath'], row['plus'], row['minus']),
                         ('移动', 'entry.py', 1, 1))
        self.assertIn('-title = 1', book.detail(one, two, 'moved.py'))
        self.assertIn('+title = 2', book.detail(one, two, 'moved.py'))
        reverse, = book.compare(two, one)['rows']
        self.assertEqual(reverse['fromPath'], 'moved.py')
        self.assertIn('-title = 2', book.detail(two, one, 'entry.py'))
        self.write('moved.py', 'title = 3\nrun()\n')
        three = book.capture(self.source)
        self.assertEqual({r['status'] for r in book.compare(one, three)['rows']}, {'删除', '新增'})
        config.write_text('broken', 'utf8')
        self.assertEqual(len(Library(self.db).compare(one, two)['rows']), 2)

    def test_workbench_lock_is_transient_but_dependency_locks_are_real(self):
        self.write("desktop.lock", "base")
        self.write("requirements/desktop.lock", "desktop")
        first = self.book.capture(self.source)
        self.write("reports/interaction/demo/workspace/.desktop.lock", "pid")
        self.write("requirements/desktop.lock", "updated")
        rows = self.book.compare(first, self.book.capture(self.source))["rows"]
        self.assertEqual([r["path"] for r in rows], ["requirements/desktop.lock"])

    def test_m01_experiment_does_not_invalidate_model_runs(self):
        from watch import Watch
        launcher = 'qa/M01/启动模型观察台.cmd'
        adapter = 'qa/M01/vector_lab/scope_trace.py'
        self.write(launcher, 'start')
        self.write(adapter, 'initial')
        first = self.book.capture(self.source)
        w = Watch(self.book.read(first))
        state = w.poll({})
        self.write('qa/M01/vector_lab/tmpxv9a_0h7/metrics.jsonl', 'example')
        self.assertEqual(state['revision'], w.poll({})['revision'])
        self.assertEqual(self.book.compare(first,self.book.capture(self.source))['rows'],[])
        self.write(launcher, 'start specialists')
        self.write(adapter, 'updated')
        self.assertEqual(w.poll({})['drift'],sorted([adapter,launcher]))

    def test_export_contains_only_file_metadata_and_escapes_names(self):
        from desktop import save_report
        import zipfile
        src = self.home/'probe.zip'
        with zipfile.ZipFile(src, 'w') as z:
            z.writestr('data/<script>.js','PRIVATE-CONTENT')
        page = self.home/'report.html'
        save_report(self.book.compare(0,self.book.capture(src)),page)
        text = page.read_text('utf-8')
        self.assertNotIn('PRIVATE-CONTENT',text)
        self.assertNotIn('"<script>.js"',text)
        self.assertNotIn(str(self.home),text)
        self.assertNotIn('src="app.js"',text)

    def test_cancel_keeps_previous_snapshot(self):
        self.write('file.py','1')
        first = self.book.capture(self.source)
        self.write('other.py','2')
        def stop(i,n,path):
            if i==2:
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.book.capture(self.source,stop)
        self.assertEqual([item['id'] for item in self.book.history()],[first])

    def test_watch_shows_new_modified_deleted_and_restored(self):
        from watch import Watch
        p = self.write('app/a.py', 'old')
        w = Watch(self.book.read(self.book.capture(self.source)))
        self.assertEqual(w.poll({})['drift'],[])
        self.write('app/b.py','new')
        p.write_text('modified')
        self.assertEqual(w.poll({})['drift'],['app/a.py','app/b.py'])
        p.unlink()
        self.assertEqual(w.poll({})['drift'],['app/a.py','app/b.py'])
        p.write_text('old')
        self.assertEqual(w.poll({})['drift'],['app/b.py'])

    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.home = Path(box.name)
        self.source = self.home / '工作版'
        self.source.mkdir()
        self.db = self.home / '历史.sqlite'
        self.book = Library(self.db)

    def write(self, path, content):
        p = self.source / path
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode())
        return p

    def test_compare_same_folder_after_restart(self):
        p = self.write('app/native_app/main.py', 'title="旧"\n')
        self.write('old.txt', 'removed')
        self.write('same.jpg', b'\0\1')
        first = self.book.capture(self.source)
        self.write('app/native_app/main.py', 'title="新"\n')
        self.write('new.js', 'let b = 2\n')
        (self.source/'old.txt').unlink()
        last = self.book.capture(self.source)
        book = Library(self.db)
        delta = book.compare(first, last)
        self.assertEqual(delta['same'], 1)
        changes = {i['path']:i for i in delta['rows']}
        self.assertEqual({k:v['status'] for k,v in changes.items()},
                         {'new.js':'新增', 'old.txt':'删除', 'app/native_app/main.py':'修改'})
        self.assertEqual(changes['app/native_app/main.py']['newHash'], hashlib.sha256(p.read_bytes()).hexdigest())
        self.assertEqual((changes['app/native_app/main.py']['plus'], changes['app/native_app/main.py']['minus']), (1, 1))
        diff = book.detail(first, last, 'app/native_app/main.py')
        self.assertIn('-title="旧"', diff)
        self.assertIn('+title="新"', diff)
        self.assertEqual(len(book.history()), 2)
        self.assertEqual(book.compare(last, self.book.capture(self.source))['rows'], [])

    def test_report_files_do_not_inflate_product_count_and_unique_move(self):
        self.write('app/original.py','def ask():\n    return 2\n')
        first = self.book.capture(self.source)
        (self.source/'app/original.py').rename(self.source/'app/moved.py')
        self.write('reports/live2d/test.xml','<testsuite/>')
        self.write('app/native_app/live2d/stage.py','pass\n')
        self.write('tests/live2d/test_stage.py','pass\n')
        self.write('README.md','说明\n')
        self.write('reports/live2d/test.py','new\n')
        result = self.book.compare(first, self.book.capture(self.source))
        rows = {i['path']:i for i in result['rows']}
        self.assertEqual(rows['app/moved.py']['status'], '移动')
        self.assertEqual(rows['app/moved.py']['fromPath'], 'app/original.py')
        self.assertEqual(rows['app/native_app/live2d/stage.py']['module'],'Live2D 动作')
        self.assertEqual(rows['tests/live2d/test_stage.py']['group'],'测试工具')
        self.assertEqual(rows['reports/live2d/test.py']['group'],'验收产物')
        self.assertEqual(rows['README.md']['group'],'文档')
        self.assertEqual(len(rows),6)

    def test_wrapped_zip_counts_content_and_skips_noise(self):
        import zipfile
        self.write('app/a.py', 'print(12)\n')
        self.write('app/b.bin', b'\0\1')
        self.write('.env', 'SECRET-STRING')
        self.write('node_modules/private.js', 'skip')
        first = self.book.capture(self.source)
        archive = self.home/'第二版.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('项目/app/a.py', 'print(12)\n')
            z.writestr('项目/app/b.bin', b'\0\2')
            z.writestr('项目/.env', 'NEW-STRING')
            z.writestr('项目/目录/名.txt', '文件')
            z.writestr('项目/.venv/lib/a.py', 'skip')
        last = self.book.capture(archive)
        delta = self.book.compare(first, last)
        rows = {i['path']:i for i in delta['rows']}
        self.assertEqual(set(rows), {'app/b.bin', '.env', '目录/名.txt'})
        self.assertEqual(delta['same'], 1)
        self.assertIsNone(rows['app/b.bin']['plus'])
        self.assertNotIn('SECRET-STRING', self.book.detail(first, last, '.env'))
        self.assertFalse((self.home/'项目').exists())

    def test_invalid_input_does_not_advance_history(self):
        import zipfile
        self.write('foo.txt','ok')
        self.book.capture(self.source)
        broken = self.home/'invalid.zip'
        with zipfile.ZipFile(broken, 'w') as z:
            z.writestr('foo.txt','new')
            z.writestr('../escape.txt','error')
        empty = self.home/'empty'
        empty.mkdir()
        for path in (empty, broken, self.home):
            with self.assertRaises(ValueError):
                self.book.capture(path)
        self.assertEqual(len(self.book.history()), 1)
