import os, sqlite3, hashlib, hmac, secrets, json, re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row

load_dotenv()
ROOT = Path(__file__).resolve().parent
DB_PATH = Path('/tmp/edupath-local.db')
DATABASE_URL = os.getenv('DATABASE_URL', '').strip()
SECRET = os.getenv('APP_SECRET', 'change-this-secret-before-deployment')
if os.getenv('VERCEL') and not DATABASE_URL:
    raise RuntimeError('DATABASE_URL is required on Vercel. Connect a managed PostgreSQL database such as Neon.')
app = FastAPI(title='EduPath AI API', version='1.0.0')
# Static assets are served by Vercel from public/static via its CDN.

MODULES = {
 'admission': ('AI Admission Assistant', 'Act as an education admissions guidance assistant. Help compare course/college fit, explain typical eligibility, documents and application planning. Never invent current deadlines, fees, or official requirements; clearly say what must be verified on the institution website.'),
 'performance': ('Student Performance Insights', 'Act as an academic support assistant. Review only the information supplied. Explain patterns and give practical study interventions. Do not claim certainty or label a student. State that estimates are guidance, not guaranteed predictions.'),
 'resume': ('AI Resume Analyzer', 'Act as a professional resume reviewer. Give an overall assessment, strengths, missing details, ATS readability suggestions, and concrete bullet rewrites. Do not invent experience or qualifications.'),
 'career': ('Career Recommendation Engine', 'Act as a career guidance counselor. Map interests, skills, education and constraints to realistic career options, explain why, identify skill gaps and next steps. Avoid claiming one career is objectively best.'),
 'learning': ('Personalized Learning Path Generator', 'Create a realistic learning roadmap with milestones, weekly schedule, practice tasks and ways to measure progress based on the learner input.'),
 'interview': ('AI Interview Preparation Assistant', 'Run interview preparation. Provide role-relevant questions, strong answer structures, sample answers clearly marked as examples, and feedback criteria. Do not fabricate the user’s experience.'),
 'study': ('Study Support Assistant', 'Help organize student tasks, academic goals, and study plans. Be clear, encouraging and actionable.')
}

class AuthInput(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str
    password: str = Field(min_length=8, max_length=128)
    role: str = 'student'
class LoginInput(BaseModel):
    email: str
    password: str
class GenerateInput(BaseModel):
    module: str
    details: str = Field(min_length=3, max_length=12000)
    language: str = 'English'
class StudentInput(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str
    course: str = ''
    year: str = ''
    attendance: float = Field(default=0, ge=0, le=100)
    marks: float = Field(default=0, ge=0, le=100)

class PGCursor:
    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid
    def fetchone(self): return self._cursor.fetchone()
    def fetchall(self): return self._cursor.fetchall()

class PGConnection:
    def __init__(self, conn): self.conn = conn
    def execute(self, sql, params=()):
        statement = sql.replace('?', '%s')
        is_insert = statement.lstrip().upper().startswith('INSERT INTO')
        if is_insert and 'RETURNING' not in statement.upper():
            statement = statement.rstrip().rstrip(';') + ' RETURNING id'
        cur = self.conn.execute(statement, params)
        lastrowid = None
        if is_insert:
            row = cur.fetchone()
            if row: lastrowid = row['id']
        return PGCursor(cur, lastrowid)

@contextmanager
def db():
    if DATABASE_URL:
        conn = psycopg.connect(DATABASE_URL, row_factory=dict_row, sslmode='require')
        try:
            yield PGConnection(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

def init_db():
    with db() as con:
        if DATABASE_URL:
            con.execute('''CREATE TABLE IF NOT EXISTS users(id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'student', created_at TEXT NOT NULL)''')
            con.execute('''CREATE TABLE IF NOT EXISTS students(id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, course TEXT, year TEXT, attendance DOUBLE PRECISION, marks DOUBLE PRECISION, created_by BIGINT, created_at TEXT NOT NULL)''')
            con.execute('''CREATE TABLE IF NOT EXISTS history(id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, module TEXT NOT NULL, prompt TEXT NOT NULL, result TEXT NOT NULL, created_at TEXT NOT NULL)''')
        else:
            con.execute('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'student', created_at TEXT NOT NULL)''')
            con.execute('''CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, course TEXT, year TEXT, attendance REAL, marks REAL, created_by INTEGER, created_at TEXT NOT NULL)''')
            con.execute('''CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, module TEXT NOT NULL, prompt TEXT NOT NULL, result TEXT NOT NULL, created_at TEXT NOT NULL)''')
init_db()

def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 240000).hex()
    return salt, digest

def make_token(user_id):
    payload = f'{user_id}:{int((datetime.now(timezone.utc)+timedelta(days=7)).timestamp())}'
    sig = hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f'{payload}:{sig}'

def get_user(authorization: Optional[str] = Header(default=None)):
    if not authorization or not authorization.startswith('Bearer '):
        raise HTTPException(401, 'Please sign in to continue.')
    try:
        raw = authorization[7:]
        uid, expiry, sig = raw.split(':')
        payload = f'{uid}:{expiry}'
        expected = hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected) or int(expiry) < int(datetime.now(timezone.utc).timestamp()):
            raise ValueError()
        with db() as con:
            user = con.execute('SELECT id,name,email,role FROM users WHERE id=?', (int(uid),)).fetchone()
        if not user: raise ValueError()
        return dict(user)
    except Exception:
        raise HTTPException(401, 'Your session has expired. Please sign in again.')

def require_admin(user=Depends(get_user)):
    if user['role'] != 'admin': raise HTTPException(403, 'Admin access is required for student management.')
    return user

@app.get('/')
def home(): return FileResponse(ROOT / 'public' / 'index.html')

@app.get('/api/health')
def health(): return {'status':'ok','ai_configured':bool(os.getenv('OPENAI_API_KEY')),'database':'postgresql' if DATABASE_URL else 'sqlite-local'}

@app.post('/api/register')
def register(data: AuthInput):
    email = data.email.strip().lower()
    if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email): raise HTTPException(400, 'Enter a valid email address.')
    role = 'admin' if data.role == 'admin' and os.getenv('ALLOW_ADMIN_SIGNUP') == 'true' else 'student'
    salt, digest = hash_password(data.password)
    try:
        with db() as con:
            cur = con.execute('INSERT INTO users(name,email,salt,password_hash,role,created_at) VALUES(?,?,?,?,?,?)', (data.name.strip(),email,salt,digest,role,datetime.now(timezone.utc).isoformat()))
            uid = cur.lastrowid
    except (sqlite3.IntegrityError, psycopg.IntegrityError): raise HTTPException(409, 'An account with this email already exists.')
    return {'token':make_token(uid),'user':{'id':uid,'name':data.name.strip(),'email':email,'role':role}}

@app.post('/api/login')
def login(data: LoginInput):
    with db() as con: user = con.execute('SELECT * FROM users WHERE email=?', (data.email.strip().lower(),)).fetchone()
    if not user: raise HTTPException(401, 'Incorrect email or password.')
    _, digest = hash_password(data.password, user['salt'])
    if not hmac.compare_digest(digest, user['password_hash']): raise HTTPException(401, 'Incorrect email or password.')
    return {'token':make_token(user['id']),'user':{'id':user['id'],'name':user['name'],'email':user['email'],'role':user['role']}}

@app.get('/api/me')
def me(user=Depends(get_user)): return {'user':user}

@app.post('/api/generate')
def generate(data: GenerateInput, user=Depends(get_user)):
    if data.module not in MODULES: raise HTTPException(400, 'Unknown AI module.')
    title, instructions = MODULES[data.module]
    api_key = os.getenv('OPENAI_API_KEY')
    if api_key:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
            model = os.getenv('OPENAI_MODEL', 'gpt-5.5')
            response = client.responses.create(
                model=model,
                instructions=f'{instructions}\nRespond in {data.language}. Use clear headings and practical steps. Be honest about uncertainty and do not invent facts.',
                input=data.details
            )
            output = response.output_text
            mode = 'AI'
        except Exception as exc:
            # Surface a helpful error rather than silently pretending that demo output is AI.
            msg = str(exc)
            if 'authentication' in msg.lower() or 'api key' in msg.lower():
                raise HTTPException(502, 'The AI provider rejected the API key. Check OPENAI_API_KEY in your .env file.')
            raise HTTPException(502, f'AI request failed. Check API billing, model access, and internet connection. Details: {msg[:240]}')
    else:
        output = demo_result(data.module, data.details, data.language)
        mode = 'DEMO'
    with db() as con:
        con.execute('INSERT INTO history(user_id,module,prompt,result,created_at) VALUES(?,?,?,?,?)', (user['id'],data.module,data.details,output,datetime.now(timezone.utc).isoformat()))
    return {'title':title,'result':output,'mode':mode,'message': 'AI-generated result.' if mode=='AI' else 'Demo mode: add an OpenAI API key to enable real AI responses.'}

def demo_result(module, details, language):
    title = MODULES[module][0]
    if language.lower() not in ('english','en'):
        return f'{title} — Demo mode\n\nYour selected language is {language}. Connect an OpenAI API key in the backend .env file to generate a full response in this language.\n\nInformation received:\n{details[:1600]}'
    return f'''{title} — Demo mode\n\nYour request has been received:\n{details[:1600]}\n\nSuggested next steps:\n1. Review the information and identify your main goal.\n2. Gather any missing details or supporting documents.\n3. Break the goal into small, measurable actions.\n4. Track progress weekly and update your plan.\n\nThis is a local demo response, not an AI assessment. Add OPENAI_API_KEY to the backend .env file to enable real AI-generated guidance.'''

@app.get('/api/students')
def list_students(user=Depends(require_admin)):
    with db() as con:
        rows = con.execute('SELECT id,name,email,course,year,attendance,marks,created_at FROM students ORDER BY id DESC').fetchall()
    return {'students':[dict(r) for r in rows]}

@app.post('/api/students')
def add_student(data: StudentInput, user=Depends(require_admin)):
    with db() as con:
        cur = con.execute('INSERT INTO students(name,email,course,year,attendance,marks,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)', (data.name.strip(),data.email.strip().lower(),data.course,data.year,data.attendance,data.marks,user['id'],datetime.now(timezone.utc).isoformat()))
    return {'id':cur.lastrowid,'message':'Student record added.'}

@app.delete('/api/students/{student_id}')
def delete_student(student_id:int, user=Depends(require_admin)):
    with db() as con:
        cur = con.execute('DELETE FROM students WHERE id=?', (student_id,))
    if not cur.rowcount: raise HTTPException(404, 'Student record not found.')
    return {'message':'Student record deleted.'}

@app.get('/api/history')
def history(user=Depends(get_user)):
    with db() as con:
        rows = con.execute('SELECT id,module,prompt,result,created_at FROM history WHERE user_id=? ORDER BY id DESC LIMIT 20', (user['id'],)).fetchall()
    return {'history':[dict(r) for r in rows]}
