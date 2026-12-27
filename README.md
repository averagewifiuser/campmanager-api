# CampManager API

The server behind CampManager: camps, registrations, payments, rooms, meals and the team that runs them. Flask, SQLAlchemy and PostgreSQL. The web app is in the `campmanager-web` repository, and the two are released together.

## Run it on your computer

```
python -m venv env
env/Scripts/activate            # on Mac or Linux: source env/bin/activate
pip install -r requirements.txt
cp env.example .env
python run.py
```

It starts at `http://localhost:5000` with an SQLite database, and brings the tables up to date each time it starts. `/docs` lists every route.

## Test it

```
python -m pytest tests
```

To run the same tests on PostgreSQL, set `TEST_DATABASE_URI` to an empty throwaway database first.

## Settings

| Name | What it is for |
|---|---|
| `FLASK_ENV` | Must be `production` on the live server. Without it the server runs with development settings and skips the secret check below |
| `SECRET_KEY` | Signs people in. The live server will not start without it |
| `JWT_SECRET_KEY` | Uses `SECRET_KEY` when empty |
| `SQLALCHEMY_DATABASE_URI` | The database |
| `FRONTEND_URL` | Where the web app is. Used for links in texts, emails and QR codes |
| `CORS_ORIGINS` | The web app addresses allowed to call the live server, separated by commas |
| `SMS_API_KEY`, `SMTP2GO_API_KEY` | Sending texts and emails |
| `RATELIMIT_STORAGE_URI` | Only needed with more than one server process, so they share one count of tries |

## Release it

1. Back up the live database.
2. Run `python release_check.py "<database address>"` and keep the output. It only reads.
3. Release this and the web app together. The tables are updated when the server starts.
4. Run `release_check.py` again. The counts and money totals must be the same.

The check also names everyone who will become a manager, accounts with no camp, and overpayments that may be counted twice. Read those lists before releasing.

## Find your way around

| Where | What |
|---|---|
| [docs/access-and-money-rules.md](docs/access-and-money-rules.md) | The rules every route keeps, and the tests that hold them |
| [API_DOCUMENTATION.md](API_DOCUMENTATION.md) | Signing in, limits, and who may call each route |
| `app/_shared/access.py` | Who may call what. A new route needs a line here |
| `app/organisation/` | Organisations, the team, jobs, churches and settings |
| `app/camp/` | Everything inside a camp |
| `app/user/` | Staff accounts and signing in |
| `migrations/` | Changes to the tables |
