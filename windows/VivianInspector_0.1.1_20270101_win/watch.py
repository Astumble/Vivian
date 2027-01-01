"""Compare live project assets against the selected snapshot with a small stat cache."""
from pathlib import Path
from datetime import datetime
import hashlib
import os
from runtime import inventory
from scanner import ignore, private_entry
from inspector import classify


class Watch:
    def __init__(self, snapshot, *, adjacent=False, lazy_baseline=False):
        self.adjacent = adjacent
        self.source = snapshot.get('source','')
        self.files = None if lazy_baseline else {k:v[0] for k,v in snapshot.get('files',{}).items() if self.watched(k)}
        self.cache = {}

    @staticmethod
    def watched(p):
        return (classify(p)[0]=='产品' or p.startswith('qa/M01/vector_lab/') or
                p=='qa/M01/启动模型观察台.cmd' or
                p.startswith('reports/gsv_training/samples/fixture-'))

    def current(self):
        root = Path(self.source)
        todo, files = [root], {}
        while todo:
            folder = todo.pop()
            with os.scandir(folder) as items:
                for f in items:
                    if f.is_symlink() or (hasattr(f,'is_junction') and f.is_junction()):
                        continue
                    path = Path(f.path)
                    p = path.relative_to(root).as_posix()
                    if self.adjacent and private_entry(p+'/' if f.is_dir() else p):
                        continue
                    if f.is_dir():
                        if p.split('/')[0] in ('qa','reports'):
                            if not any((p+'/').startswith(s) or s.startswith(p+'/') for s in
                                ('qa/M01/vector_lab/', 'reports/gsv_training/samples/')):
                                continue
                        if not ignore(p+'/'):
                            todo.append(path)
                    elif f.is_file() and not ignore(p) and self.watched(p):
                        s = f.stat()
                        token = (s.st_size,s.st_mtime_ns,s.st_ctime_ns)
                        if self.cache.get(p, (None,))[0] != token:
                            with path.open('rb') as fp:
                                self.cache[p] = (token,hashlib.file_digest(fp,'sha256').hexdigest())
                        files[p] = self.cache[p][1]
        return files

    def poll(self, weights):
        stamp = datetime.now().strftime('%H:%M:%S')
        if not self.source or not Path(self.source).is_dir():
            return dict(at=stamp,error='实时测试需要本机项目目录。ZIP 只用于对比，请导入解压后的文件夹。')
        try:
            files = self.current()
            if self.files is None:
                self.files = files.copy()
            drift = sorted(p for p in self.files.keys()|files.keys() if self.files.get(p)!=files.get(p))
            models = inventory(Path(self.source),weights)
            return dict(at=stamp,models=models,drift=drift,weights=weights,
                        revision=hashlib.sha256(str(sorted(files.items())).encode()).hexdigest()[:12])
        except (OSError,ValueError) as exc:
            return dict(at=stamp,error='正在等文件稳定 · '+str(exc)[:160])
