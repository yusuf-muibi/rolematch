# rolematch

Finds jobs that fit a CV, explains the match and prepares applications for approval. Nothing is sent without the user approving it.

**Status: in progress.** Collecting jobs works. Scoring, the dashboard and application drafts come next.

## What works now

* Reads jobs from three sites and keeps the five kinds of role I am looking for: backend engineer, AI engineer, data analyst, business analyst and project manager.
* Marks whether someone in Nigeria can take each job, and shows the words in the advert that decided it.
* Joins the same job found on several sites into one, keeping every link.
* Respects each site's limit on visits, even after a restart, a crash or two runs at once.
* Serves the results through a private API.

| Mark | Meaning |
|---|---|
| `nigeria` | In Nigeria |
| `open` | Remote, and Nigeria is allowed |
| `check` | Remote, but the advert is unclear or contradicts itself |
| `closed` | Remote, but limited to other places |
| `relocation` | On site in another country |

## Where the jobs come from

| Site | How it is read | Shortest gap between visits |
|---|---|---|
| [MyJobMag](https://www.myjobmag.com) | Three public field pages, slowly. Its `robots.txt` is followed and each advert is opened once | 6 hours |
| [Jobicy](https://jobicy.com) | Its [public API](https://jobicy.com/jobs-rss-feed), worldwide and EMEA jobs only | 1 hour |
| [Remotive](https://remotive.com) | Its public API | 6 hours |

Every job keeps its original link and names the site it came from. The API needs a key because this is a personal tool, not a public job board.

## Run it

You need Python 3.12 or newer and PostgreSQL.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/rolematch
export ROLEMATCH_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
alembic upgrade head
python -m app.collect     # read the sites
python -m app.report      # see what was found
uvicorn app.main:app      # start the API
```

```bash
curl -H "Authorization: Bearer $ROLEMATCH_API_KEY" "localhost:8000/api/jobs?role=backend_engineer&reach=nigeria&reach=open"
```

| Endpoint | Returns |
|---|---|
| `GET /health` | Whether the app and its database are up. No key needed |
| `GET /api/jobs` | Jobs still accepting applications, newest first. `closed` jobs appear only with `reach=closed`. Filters: `role`, `reach`, `q`, `include_expired`, `limit`, `offset` |
| `GET /api/jobs/{id}` | One job with its full description |
| `GET /api/sources` | When each site was last read, and any problem |

## Tests

```bash
pytest
```

Tests use invented adverts and never contact the sites. They run on SQLite by default. Set `TEST_DATABASE_URL` to an **empty** PostgreSQL database to include the tests for several runs at once. The tests erase that database.

## Known limits

* Roles are chosen from the job title alone, so an unusual title can be missed.
* The location rules read English phrases. When unsure they say `check`, not `open`.
* Changing a rule affects new jobs only. Jobs already stored keep their mark.

## Privacy

CVs, contact details and API keys stay out of this repository.

## License

MIT
