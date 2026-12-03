import hashlib
import json
from pathlib import Path
import sqlite3
import time
from contextlib import contextmanager

class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, at REAL, kind TEXT, message TEXT);
                CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY, parent TEXT, at REAL,
                    status TEXT, objective TEXT, hypothesis TEXT, payload TEXT);
                CREATE TABLE IF NOT EXISTS memory(id TEXT PRIMARY KEY, at REAL, category TEXT,
                    content TEXT, uses INTEGER DEFAULT 0);
                CREATE VIRTUAL TABLE IF NOT EXISTS memory_search USING fts5(id UNINDEXED, content);
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.root/'history.sqlite', timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, key, default=None):
        with self.connect() as db:
            row = db.execute('SELECT value FROM state WHERE key=?', (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO state VALUES(?,?)', (key, json.dumps(value)))

    def event(self, kind, message):
        with self.connect() as db:
            db.execute('INSERT INTO events(at,kind,message) VALUES(?,?,?)', (time.time(), kind, str(message)[:20000]))

    def remember(self, category, content):
        digest = hashlib.sha256((category+'\n'+content).encode()).hexdigest()
        with self.connect() as db:
            if not db.execute('SELECT 1 FROM memory WHERE id=?', (digest,)).fetchone():
                db.execute('INSERT INTO memory(id,at,category,content) VALUES(?,?,?,?)',
                           (digest, time.time(), category, content))
                db.execute('INSERT INTO memory_search VALUES(?,?)', (digest, content))
        return digest

    def memories(self, query='', limit=50):
        with self.connect() as db:
            if query.strip():
                import re
                terms = re.findall(r'\w+', query)[:12]
                expression = ' OR '.join('"'+x+'"' for x in terms)
                if not expression:
                    return []
                return [dict(r) for r in db.execute('''SELECT m.* FROM memory_search f
                    JOIN memory m ON m.id=f.id WHERE memory_search MATCH ? ORDER BY rank LIMIT ?''',
                    (expression, limit))]
            return [dict(r) for r in db.execute('SELECT * FROM memory ORDER BY at DESC LIMIT ?', (limit,))]

    def experiment(self, identifier, parent, objective, hypothesis, payload, status='running'):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO experiments VALUES(?,?,?,?,?,?,?)',
                       (identifier, parent, time.time(), status, objective, hypothesis, json.dumps(payload)))

    def experiments(self, limit=200):
        with self.connect() as db:
            return [{**dict(r), 'payload': json.loads(r['payload'])} for r in db.execute(
                'SELECT * FROM experiments ORDER BY at DESC LIMIT ?', (limit,))]

    def events(self, limit=200):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM events ORDER BY id DESC LIMIT ?', (limit,))]
