"""Immutable imports. Original paths are never used to reconstruct a past comparison."""
from collections import Counter
import difflib
from scanner import scan
import json
import sqlite3
import zlib
from contextlib import closing
from datetime import datetime
from pathlib import Path


def pack(data):
    return zlib.compress(json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode(), 3)


def lines(db, item):
    if not item:
        return []
    sha, size, preview = item
    if not preview:
        return None
    content, = db.execute('SELECT data FROM texts WHERE sha=?', (sha,)).fetchone()
    return zlib.decompress(content).decode().splitlines(keepends=True)


def count_lines(left, right):
    if left is None or right is None:
        return None, None
    if not left or not right:
        return len(right), len(left)
    matches = sum(block.size for block in difflib.SequenceMatcher(None, left, right).get_matching_blocks())
    return len(right) - matches, len(left) - matches


def classify(path):
    p = path.lower()
    if p.startswith('reports/'):
        return '验收产物','验收产物'
    if p.startswith('qa/m01/vector_lab/') or (p.startswith('qa/m01/') and p.endswith('观察台.cmd')):
        return '测试工具','M01 模型观察台'
    if p.startswith(('tests/','qa/','scripts/','.agents/','app/tests/')) or '/tests/' in p or p.startswith('verify-'):
        group = '测试工具'
    elif p.endswith(('.md','.rst')) or p.startswith(('docs/','doc/')):
        group = '文档'
    else:
        group = '产品'
    rules = [
        ('记忆与偏好',('memory','m01','m02','bge-small','personal.py')),
        ('Live2D 动作',('live2d','director.py','stage_tool','pet_window.py')),
        ('回复预测',('predict','forecast')),
        ('桌面操作',('/interaction/windows','/interaction/desktop','/interaction/guide','localocr','interaction-windows','desktop_guide')),
        ('语音与训练',('gsv_training','cam-plus','interaction-voice','/interaction/speech',
            '/interaction/audio','/interaction/wasapi','/interaction/listening','/interaction/quality',
            '/interaction/studio','/interaction/model','/interaction/library','voice_')),
        ('交互控制台',('interaction','companion.py')),
        ('工作流',('flow-','flow_','orchestration','graph-','graph_')),
        ('工作台界面',('/ui/','workspace_ui','workspace_probe','studio.py','key_window.py')),
        ('Agent 与服务',('agents/','/workbench/','hive','harness/','contracts/')),
        ('桌面与启动',('vivian.exe','/native_app/','build-gui')),
    ]
    for name, parts in rules:
        if any(s in p for s in parts):
            return group, name
    return group, '其他项目文件'


def read_moves(path):
    """Optional local migration records. Paths are keys in snapshots, never opened."""
    try:
        entries = json.loads(path.read_text('utf8'))
        if not isinstance(entries, list):
            return ()
        keys = ('original', 'current', 'old_sha256', 'new_sha256')
        return tuple(tuple(item[k] for k in keys) for item in entries
                     if isinstance(item, dict) and all(isinstance(item.get(k), str) for k in keys))
    except (OSError, ValueError, RecursionError):
        return ()


def recorded_moves(a, b, records):
    """Pair only unambiguous removals/additions with the exact registered content."""
    pairs = set()
    for src, dst, before, after in records:
        for old, new, left, right in ((src, dst, before, after), (dst, src, after, before)):
            if (old in a and old not in b and new in b and new not in a
                    and a[old][0] == left and b[new][0] == right
                    and not old.startswith('reports/') and not new.startswith('reports/')):
                pairs.add((old, new))
    old_counts = Counter(old for old, _ in pairs)
    new_counts = Counter(new for _, new in pairs)
    return {new: old for old, new in pairs if old_counts[old] == new_counts[new] == 1}


def changes(db, a, b, records=()):
    paths = a.keys() | b.keys()
    moved = recorded_moves(a, b, records)
    paired = set(moved) | set(moved.values())
    only_old, only_new = {}, {}
    for left, right, seen in ((a,b,only_old),(b,a,only_new)):
        for path in left.keys() - right.keys() - paired:
            sha, size, _ = left[path]
            if size:
                seen.setdefault((classify(path)[0],sha),[]).append(path)
    for k in only_old.keys() & only_new.keys():
        if len(only_old[k]) == len(only_new[k]) == 1:
            moved[only_new[k][0]] = only_old[k][0]
    rows, same = [], 0
    for p in sorted(paths-set(moved.values())):
        if a.get(p)==b.get(p):
            same += 1
            continue
        group, module = classify(p)
        row = change(db, p, a.get(moved.get(p,p)), b.get(p))
        if p in moved:
            row.update(status='移动',fromPath=moved[p])
        rows.append(dict(row,group=group,module=module))
    return dict(rows=rows,same=same)
def change(db, path, before, after):
    status = '修改' if before and after else '新增' if after else '删除'
    a, b = lines(db, before), lines(db, after)
    plus, minus = count_lines(a, b)
    return dict(path=path, status=status, oldHash=before[0] if before else '',
                newHash=after[0] if after else '', oldSize=before[1] if before else None,
                newSize=after[1] if after else None, plus=plus, minus=minus)


class Library:
    def __init__(self, path, *, adjacent=False):
        self.adjacent = adjacent
        self.path = Path(path)
        self.moves = read_moves(self.path.with_name('moves.json'))
        self.path.parent.mkdir(exist_ok=True, parents=True)
        with closing(self.connect()) as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS texts(sha TEXT PRIMARY KEY, data BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, name TEXT, stamp TEXT,
                    total INTEGER, content BLOB NOT NULL);
            ''')

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        if self.adjacent:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("PRAGMA temp_store=MEMORY")
        return db

    def history(self):
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute('SELECT id,name,stamp,total FROM history ORDER BY id DESC')]

    def capture(self, source, notify=lambda *args: None):
        source = Path(source).resolve(strict=True)
        if self.path.resolve().is_relative_to(source) or source == self.path.parent.resolve():
            raise ValueError('请选择单个项目版本目录，不要包含测试台自己的历史库。')
        with closing(self.connect()) as db, db:
            def save(sha, data):
                db.execute('INSERT OR IGNORE INTO texts VALUES(?,?)', (sha, zlib.compress(data)))
            snapshot = scan(source, save, notify, adjacent=self.adjacent)
            key = db.execute('INSERT INTO history(name, stamp, total, content) VALUES(?,?,?,?)',
                              (source.name, datetime.now().isoformat(' ', 'seconds'), len(snapshot['files']),
                               pack(snapshot))).lastrowid
            if self.adjacent:
                # Only the dedicated adjacent-version store uses this policy. Never open the legacy store here.
                db.execute("DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT 2)")
                db.execute("CREATE TEMP TABLE needed(sha TEXT PRIMARY KEY)")
                for content, in db.execute("SELECT content FROM history"):
                    files=json.loads(zlib.decompress(content))["files"]
                    db.executemany("INSERT OR IGNORE INTO needed VALUES(?)",
                                   ((sha,) for sha,_,preview in files.values() if preview))
                db.execute("DELETE FROM texts WHERE sha NOT IN (SELECT sha FROM needed)")
            return key

    def read(self, key):
        if not key:
            return dict(files={})
        with closing(self.connect()) as db:
            data = db.execute('SELECT content FROM history WHERE id=?', (key,)).fetchone()
            if not data:
                raise ValueError('找不到这次导入，请重新选择版本。')
            return json.loads(zlib.decompress(data[0]))

    def compare(self, start, end):
        a, b = self.read(start), self.read(end)
        with closing(self.connect()) as db:
            delta = changes(db, a['files'], b['files'], self.moves)
        return dict(delta,start=start,end=end,history=self.history(),skipped=b.get('skipped',{}),
                    oldSource=a.get('source',''),source=b.get('source',''))

    def detail(self, start, end, path):
        with closing(self.connect()) as db:
            a, b = self.read(start)['files'], self.read(end)['files']
            old = recorded_moves(a, b, self.moves).get(path, path)
            left, right = lines(db, a.get(old)), lines(db, b.get(path))
        if left is None or right is None:
            return '未保存正文，可对照文件大小与 SHA-256。'
        diff = difflib.unified_diff(left, right, '旧版', '新版', lineterm='')
        display = '\n'.join(line.rstrip('\n').replace('\r','␍')+
                            (' ⟨无末尾换行⟩' if line[:1] in ('+','-',' ') and
                             line not in ('--- 旧版','+++ 新版') and not line.endswith('\n') else '')
                            for line in diff)
        return display or '文件正文无可见行差异，可能为空文件或仅编码变化。'
