# EduPath AI — Vercel deployment package

This package adapts the EduPath AI FastAPI app for Vercel and uses managed PostgreSQL for persistent user, student, and activity data. Vercel's local filesystem is not used for persistent data.

## Deploy to Vercel (GitHub method)
1. Extract this ZIP.
2. Create a private GitHub repository and upload the contents of this folder to its root (not the containing folder).
3. Create a PostgreSQL database with Neon (or another hosted PostgreSQL provider). Copy its pooled connection string; it must include SSL.
4. In Vercel, choose **Add New → Project**, import the GitHub repository, and deploy. Vercel detects the FastAPI app in `app.py`; no custom build command is needed.
5. In Vercel → Project → Settings → Environment Variables, add:
   - `DATABASE_URL` = PostgreSQL connection string from Neon
   - `OPENAI_API_KEY` = your OpenAI API key (optional for deploy, required for real AI generation)
   - `OPENAI_MODEL` = a model available to your API account (default in code is `gpt-5.5`; change if your account uses another model)
   - `APP_SECRET` = a long random secret (at least 32 random characters)
   - `ALLOW_ADMIN_SIGNUP` = `true` only temporarily while creating your first admin account; then set it to `false`
6. Redeploy after adding environment variables.
7. Visit `https://your-project.vercel.app` and register/sign in. Check `https://your-project.vercel.app/api/health` for API/database status.

## Important setup notes
- Vercel hosts the FastAPI application; Neon/PostgreSQL stores persistent data. SQLite is used only for local development.
- Create the first administrator by temporarily setting `ALLOW_ADMIN_SIGNUP=true`, registering with role `admin` if the signup UI exposes it, then immediately set it to `false` and redeploy. If the UI has no admin-role selector, provision the admin directly in the database or request a one-time admin bootstrap endpoint before launch.
- Never commit `.env` or put API keys in browser JavaScript. Configure secrets only in Vercel Environment Variables.
- OpenAI API usage is billed separately from a ChatGPT subscription. Real AI tools need a valid API key, enabled API billing, and a model name your API project can access.

## Local run
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # Windows: copy .env.example .env
# For local SQLite testing, leave DATABASE_URL empty; set OPENAI_API_KEY for real AI.
uvicorn app:app --reload
```
Open http://127.0.0.1:8000.

## Scope and production safeguards
This is a deployable starter, not a finished institutional student information system. Performance analysis is AI guidance, not a validated predictive model. Before storing real student data, add email verification, password reset, rate limiting, audit logs, backups, privacy/retention controls, and a secure administrator provisioning process. Do not use AI outputs as the sole basis for admissions, grading, or other high-impact decisions.
