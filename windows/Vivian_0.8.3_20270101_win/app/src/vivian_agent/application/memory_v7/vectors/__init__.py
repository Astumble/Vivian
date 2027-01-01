"""Immutable project generations. Encoding never holds a SQLite write lock."""
from uuid import uuid4
import math
from contracts.v1 import Embedding, SpaceSnapshot

STATEMENTS = (
    """CREATE TABLE v12_cache(
        id INTEGER PRIMARY KEY, project TEXT, source TEXT, revision INTEGER,
        encoder TEXT, model TEXT, dimension INTEGER, body TEXT NOT NULL,
        UNIQUE(project,source,revision,encoder,model,dimension))""",
    """CREATE TABLE v12_generations(
        project TEXT, generation INTEGER, snapshot TEXT, PRIMARY KEY(project,generation))""",
    """CREATE TABLE v12_members(
        project TEXT, generation INTEGER, doc INTEGER REFERENCES v12_cache(id),
        PRIMARY KEY(project,generation,doc))""",
)


class VectorIndex:
    def __init__(self, memory):
        self.memory = memory
        self.project = memory.project

    def _latest(self, db):
        row = db.execute("""SELECT snapshot FROM v12_generations
                            WHERE project=? ORDER BY generation DESC LIMIT 1""", (self.project,)).fetchone()
        return SpaceSnapshot.model_validate_json(row[0]) if row else None

    def active(self):
        with self.memory.connect() as db:
            return self._latest(db)

    def read(self, snapshot):
        if snapshot.project_id != self.project:
            raise PermissionError("PROJECT_DENIED")
        with self.memory.connect() as db:
            db.execute("BEGIN")
            key = (self.project, snapshot.index_generation)
            row = db.execute("SELECT snapshot FROM v12_generations WHERE project=? AND generation=?", key).fetchone()
            if not row or SpaceSnapshot.model_validate_json(row[0]) != snapshot:
                raise ValueError("STALE_SNAPSHOT")
            docs = []
            for row in db.execute("""SELECT c.body FROM v12_members m JOIN v12_cache c ON c.id=m.doc
                                  WHERE m.project=? AND m.generation=? AND c.project=? ORDER BY c.source""",
                                  (*key, self.project)):
                doc = Embedding.model_validate_json(row[0])
                snapshot.check(doc)
                docs.append(doc)
            return docs

    def _epoch(self, db):
        row = db.execute("SELECT epoch FROM generations WHERE project=?", (self.project,)).fetchone()
        return row[0] if row else 0

    def rebuild(self, encoder):
        if encoder.scope.project_id != self.project or self.project not in encoder.scope.writable:
            raise PermissionError("PROJECT_DENIED")
        model = (encoder.encoder_id, encoder.revision, encoder.dimension)
        for _ in range(8):
            with self.memory.connect() as db:
                db.execute("BEGIN")
                previous = self._latest(db)
                epoch = self._epoch(db)
                if previous and previous.watermark == epoch and model == (
                        previous.encoder_id, previous.encoder_revision, previous.dimension):
                    return previous
                missing = db.execute("""SELECT s.id,n.version,n.summary FROM sessions s JOIN nodes n USING(id)
                    WHERE s.project=? AND NOT EXISTS(SELECT 1 FROM v12_cache c WHERE c.project=s.project
                    AND c.source=s.id AND c.revision=n.version AND c.encoder=? AND c.model=? AND c.dimension=?)
                    ORDER BY s.id""", (self.project, *model)).fetchall()
            snapshot = SpaceSnapshot(version="1", kind="snapshot", project_id=self.project,
                                     snapshot_id=uuid4().hex, encoder_id=model[0], encoder_revision=model[1],
                                     dimension=model[2], algorithm_revision="documents-v1", watermark=epoch,
                                     index_generation=previous.index_generation+1 if previous else 1)
            for key, version, text in missing:
                doc = encoder.document(key, version, text)
                snapshot.check(doc)
                if (doc.role != "document" or (doc.source_id, doc.source_version) != (key, version)
                        or not math.isclose(math.hypot(*doc.values), 1, abs_tol=1e-6)):
                    raise ValueError("INVALID_DOCUMENT")
                with self.memory.connect() as db:
                    db.execute("""INSERT OR IGNORE INTO v12_cache(project,source,revision,encoder,model,dimension,body)
                                  VALUES(?,?,?,?,?,?,?)""", (self.project, key, version, *model, doc.model_dump_json()))
            with self.memory.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                if self._latest(db) != previous:
                    raise ValueError("CONCURRENT_REBUILD")
                if self._epoch(db) != epoch:
                    continue
                generation = snapshot.index_generation
                db.execute("INSERT INTO v12_generations VALUES(?,?,?)",
                           (self.project, generation, snapshot.model_dump_json()))
                count = db.execute("""INSERT INTO v12_members
                    SELECT s.project,?,c.id FROM sessions s JOIN nodes n USING(id)
                    JOIN v12_cache c ON c.project=s.project AND c.source=s.id AND c.revision=n.version
                    WHERE s.project=? AND c.encoder=? AND c.model=? AND c.dimension=?""",
                                   (generation, self.project, *model)).rowcount
                if count != db.execute("SELECT count(*) FROM sessions WHERE project=?", (self.project,)).fetchone()[0]:
                    raise ValueError("INCOMPLETE_GENERATION")
                return snapshot
        raise ValueError("INDEX_BUSY")
