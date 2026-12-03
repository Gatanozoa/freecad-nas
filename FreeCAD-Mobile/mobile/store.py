"""Independent mobile archive. No dependency on CAD database or artifact volume."""
import contextlib
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time
import uuid
from cryptography.fernet import Fernet

TERMINAL = {'discussion', 'review', 'confirmed', 'failed', 'cancelled', 'interrupted', 'needs_input', 'needs_confirmation'}

def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ':' + hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 600000).hex()

def password_ok(password, hashed):
    return hmac.compare_digest(password_hash(password, hashed.split(':')[0]), hashed)

class Store:
    def __init__(self, root=None):
        self.root = Path(root or os.environ.get('DATA_DIR', '/data')).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / 'files').mkdir(exist_ok=True)
        (self.root / 'uploads').mkdir(exist_ok=True)
        self.cipher = Fernet(os.environ['MASTER_KEY'].encode())
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS account(id INTEGER PRIMARY KEY CHECK(id=1), username TEXT, password TEXT);
                CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, expires REAL);
                CREATE TABLE IF NOT EXISTS providers(id TEXT PRIMARY KEY, data TEXT, secret TEXT);
                CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT, created REAL, deleted INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, project TEXT, version INTEGER, parent TEXT,
                    provider TEXT, prompt TEXT, images TEXT, status TEXT, stage TEXT, created REAL, updated REAL,
                    script TEXT, plan TEXT, report TEXT, usage TEXT, error TEXT, remote TEXT,
                    cancel INTEGER DEFAULT 0, position INTEGER, attempt INTEGER DEFAULT 0,
                    request_id TEXT UNIQUE, config TEXT, archived INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS job_events(
                    seq INTEGER PRIMARY KEY, job_id TEXT NOT NULL, status TEXT NOT NULL,
                    stage TEXT NOT NULL, at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS job_events_order ON job_events(job_id, seq);
                CREATE TRIGGER IF NOT EXISTS log_job_creation AFTER INSERT ON jobs
                BEGIN
                    INSERT INTO job_events(job_id,status,stage,at) VALUES(new.id,new.status,new.stage,new.updated);
                END;
                CREATE TRIGGER IF NOT EXISTS log_job_progress AFTER UPDATE OF status,stage ON jobs
                WHEN old.stage IS NOT new.stage OR (
                    old.status IS NOT new.status AND NOT (
                        old.status='pending' AND new.status='working'
                    )
                )
                BEGIN
                    INSERT INTO job_events(job_id,status,stage,at)
                    VALUES(new.id,new.status,new.stage,new.updated);
                END;
                CREATE TABLE IF NOT EXISTS runtime(id INTEGER PRIMARY KEY CHECK(id=1), heartbeat REAL);
                CREATE TABLE IF NOT EXISTS attempts(ip TEXT PRIMARY KEY, count INTEGER, since REAL);
                CREATE TABLE IF NOT EXISTS preferences(name TEXT PRIMARY KEY, value TEXT);
            ''')
            db.execute('BEGIN IMMEDIATE')
            columns={row[1] for row in db.execute('PRAGMA table_info(jobs)')}
            if 'cad_health' not in columns:
                db.execute('ALTER TABLE jobs ADD COLUMN cad_health TEXT')
            if not db.execute('SELECT 1 FROM account').fetchone():
                db.execute('INSERT OR IGNORE INTO account VALUES(1,?,?)', ('admin', password_hash(os.environ.get('INITIAL_PASSWORD', 'admin'))))

    @contextlib.contextmanager
    def db(self):
        db = sqlite3.connect(self.root / 'mobile.sqlite', timeout=20)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def update(self, job_id, **fields):
        fields['updated'] = time.time()
        with self.db() as db:
            db.execute('UPDATE jobs SET ' + ','.join(k+'=?' for k in fields) + ' WHERE id=?', [*fields.values(), job_id])

    def job(self, job_id, *, history=False):
        with self.db() as db:
            if history:
                db.execute('BEGIN')
            row = db.execute('SELECT j.*,p.name FROM jobs j JOIN projects p ON j.project=p.id WHERE j.id=? AND p.deleted=0', (job_id,)).fetchone()
            if not row:
                raise LookupError('任务不存在')
            result = dict(row)
            if history:
                result['events'] = [dict(event) for event in db.execute(
                    'SELECT status,stage,at FROM job_events WHERE job_id=? ORDER BY seq', (job_id,)
                )]
        for key in ('images', 'plan', 'report', 'usage', 'cad_health'):
            result[key] = json.loads(result[key]) if result[key] else ([] if key in ('images','usage') else None)
        result.pop('config', None)
        return result

    def provider(self, provider_id, secret=False):
        with self.db() as db:
            row = db.execute('SELECT * FROM providers WHERE id=?', (provider_id,)).fetchone()
        if not row:
            raise ValueError('请选择有效的模型配置')
        data = json.loads(row['data'])
        data['id'] = row['id']
        if secret:
            data['key'] = self.cipher.decrypt(row['secret'].encode()).decode()
        else:
            data['has_key'] = True
        return data

    def default_provider(self):
        with self.db() as db:
            row=db.execute("SELECT value FROM preferences WHERE name='default_provider'").fetchone()
            if row and db.execute('SELECT 1 FROM providers WHERE id=?',(row[0],)).fetchone():
                return row[0]
            first=db.execute('SELECT id FROM providers ORDER BY rowid LIMIT 1').fetchone()
            return first[0] if first else None

    @staticmethod
    def request_key(request_id, prompt, provider, images, parent, demo):
        payload = json.dumps([prompt, provider, images, parent, demo], sort_keys=True).encode()
        return request_id + ':' + hashlib.sha256(payload).hexdigest()

    def submitted_job(self, request_id, prompt, provider, images, parent, demo):
        if not request_id:
            return None
        key = self.request_key(request_id, prompt, provider, images, parent, demo)
        with self.db() as db:
            row = db.execute('SELECT id FROM jobs WHERE request_id=?', (key,)).fetchone()
        return row['id'] if row else None

    def submit(self, prompt, provider, images, parent=None, demo=False, request_id=None, *,
               confirmed_values=None, parent_revision=None, prepared_plan=None):
        job_id = str(uuid.uuid4())
        idem = self.request_key(request_id or job_id, prompt, provider, images, parent, demo)
        config = self.provider(provider, True) if not demo else {}
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT id FROM jobs WHERE request_id=?', (idem,)).fetchone()
            if old:
                return old['id']
            if db.execute("SELECT count(*) FROM jobs WHERE status IN ('pending','working','cancelling')").fetchone()[0] >= 20:
                raise ValueError('待处理任务已满，请等待或取消部分任务')
            if parent:
                base = db.execute('SELECT j.* FROM jobs j JOIN projects p ON p.id=j.project WHERE j.id=? AND p.deleted=0', (parent,)).fetchone()
                if not base:
                    raise ValueError('原版本不存在')
                project = base['project']
                version = db.execute('SELECT max(version)+1 FROM jobs WHERE project=?', (project,)).fetchone()[0]
                if confirmed_values is not None and (
                    version != base['version']+1 or base['status'] not in ('needs_input','needs_confirmation')
                    or (parent_revision is not None and parent_revision != base['updated'])
                ):
                    raise ValueError('尺寸卡片已更新，请打开最新版本')
            else:
                project, version = str(uuid.uuid4()), 1
                db.execute('INSERT INTO projects(id,name,created) VALUES(?,?,?)', (project, '固定零件测试' if demo else prompt[:32], time.time()))
            # Snapshot encrypted credentials so changing a provider cannot change a running job.
            snapshot = self.cipher.encrypt(json.dumps(config).encode()).decode()
            now = time.time()
            stage = 'demo' if demo else 'pending'
            plan, script = None, None
            if confirmed_values is not None:
                stage = 'dimensions_confirmed'
                if prepared_plan is None:
                    plan = json.dumps({'card_values': confirmed_values}, ensure_ascii=False)
                else:
                    accepted = {key: value for key, value in prepared_plan.items() if key != 'script'}
                    accepted['measurement_confirmed_at'] = now
                    plan = json.dumps(accepted, ensure_ascii=False)
                    script = prepared_plan['script']
            db.execute('''INSERT INTO jobs(id,project,version,parent,provider,prompt,images,status,stage,created,updated,request_id,config,plan,script)
                VALUES(?,?,?,?,?,?,?,'pending',?,?,?,?,?,?,?)''',
                (job_id,project,version,parent,provider,prompt,json.dumps(images),stage,now,now,idem,snapshot,plan,script))
        return job_id

    def safe_error(self, message):
        text = str(message)
        with self.db() as db:
            secrets_to_hide = [self.cipher.decrypt(r[0].encode()).decode() for r in db.execute('SELECT secret FROM providers')]
            for row in db.execute('SELECT config FROM jobs WHERE config IS NOT NULL'):
                config = json.loads(self.cipher.decrypt(row[0].encode()))
                if config.get('key'):
                    secrets_to_hide.append(config['key'])
        secrets_to_hide.append(os.environ.get('CAD_TOKEN', ''))
        for key in secrets_to_hide:
            if key:
                text = text.replace(key, '[已隐藏]')
        return text[:3000]
