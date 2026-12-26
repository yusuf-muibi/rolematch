# rolematch

Finds jobs that fit a CV, explains the match and prepares applications for approval. Nothing is sent until the user approves it and presses send.

**Status: in progress.** Collecting jobs, scoring them, the web dashboard, application drafts, approval, follow up tracking, starting it with one command, and running it on a server work.

## Start it

You need [Python 3.12 or newer](https://www.python.org/downloads/) and an internet connection. On Ubuntu or Debian also run `sudo apt install python3-venv`.

1. Get the code: `git clone https://github.com/yusuf-muibi/rolematch`, or choose **Code**, then **Download ZIP** on GitHub and unpack it.
2. Open a terminal in that folder and run `python start.py`. On macOS and Linux it may be `python3 start.py`. The first time takes a minute or two.
3. Open <http://localhost:8000> and sign in with the key it shows.
4. Choose **Profile** and put your own roles, years, skills and degree in place of the invented person. Save it and the jobs are scored.
5. When you want drafts, do the same with the facts below it, using only true ones.

Press Ctrl+C to stop, and run the same command to start again. While it runs, it reads each job site again whenever its gap in [the table below](#where-the-jobs-come-from) has passed. The first time, leave the window open until it says it has finished.

**On Windows it can run by itself.** Run `python start.py --background on` once. From then on it starts without a window each time you sign in, and keeps looking for new jobs while the computer is on. `python start.py --background off` ends that.

Everything of yours is in the `private` folder and the `.env` file, which git ignores. Copy both to keep a backup or move to another computer. To update, get the new code and start it again: your files are kept and the database is brought up to date.

| If you want to | Do this |
|---|---|
| Use another port | `python start.py --port 8001` |
| Start without reading the job sites | `python start.py --no-read` |
| Run by itself, or stop doing so (Windows) | `python start.py --background on`, or `off` |
| Use the dates of another place | Change `ROLEMATCH_TIMEZONE` in `.env`, such as `Europe/London` |
| Use PostgreSQL | Put its address in `DATABASE_URL` in `.env`. Jobs already stored are not moved |

## Put it on a server

Then it looks for jobs day and night, and opens on your phone too. One copy serves one person: it has one key and one profile, so give each person their own copy.

The `Dockerfile` is all a host needs. These are the steps on [Railway](https://railway.com):

1. Choose **New Project**, then **Deploy from GitHub repo**, and pick your copy of this repository. The first start stops with a message until the next two steps are done.
2. Right click the empty canvas, choose **Volume**, connect it to the service and enter `/data` as the mount path. Your profile, jobs and applications live there.
3. In the service, open **Variables** and add `ROLEMATCH_API_KEY` with a long random value of at least 20 characters. It is the only thing between the internet and your applications. Then deploy.
4. In **Settings**, under **Networking**, choose **Generate Domain**. Open the address, sign in with the key and fill in **Profile**.

Elsewhere, run the container with a volume on `/data`:

```bash
docker build -t rolematch .
docker run -d -p 8000:8000 -v rolematch:/data -e ROLEMATCH_API_KEY=your-long-random-value rolematch
```

The cookie needs HTTPS away from your own computer, which Railway provides.

**To move everything from your computer,** choose **Download a backup** on the Profile page there, and **Bring in a backup** on the Profile page of the server. Then connect Gmail again, after adding the server's address at Google.

**Before you rely on it,** turn on **Ask for a code too** under **Signing in**. A stolen key alone then opens nothing. If you lose the phone, set `ROLEMATCH_SKIP_CODE=yes` where the server runs, sign in with the key, turn the code off and remove the setting.

## What works now

* Reads jobs from three sites and keeps seven kinds of role: backend engineer (with full stack), front end developer (with web developer), AI engineer, data scientist, data analyst, business analyst and project manager.
* Shows only the roles on your own list, so two people can use the same code for different work. The other roles are one click away.
* Marks whether someone in Nigeria can take each job, and shows the words in the advert that decided it.
* Joins the same job found on several sites into one, keeping every link.
* Scores each job out of 100 against a CV profile, and shows the matches, the gaps, anything it does not recognise and the reason for every point.
* Reads the sites again by itself for as long as it runs, on your computer or on a server.
* Respects each site's limit on visits, even after a restart, a crash or two runs at once.
* Shows the matches in a private web dashboard with search and filters, for a computer or a phone, in light or dark.
* Reads how each advert wants to be answered: which address, which subject line and what to attach, or which website.
* Drafts an email and a cover letter for a job, using only facts you wrote down yourself, addressed the way the advert asks.
* Can have Gemini write that email and letter around one employer, from the advert, their own website and your facts, then checks what it wrote.
* Keeps your answers to the questions that forms repeat, ready to paste.
* Sends an approved application from your own Gmail when you press the button, with the CV for that kind of role attached.
* Finds the answers in your Gmail, says what each one looks like and asks you to confirm before anything changes.
* Sends a follow up in the same conversation when you press the button, and can email you a short summary each morning.
* Keeps each application you approve, records what happened to it, and says when to follow up.
* Serves the same results through a private API.

![The dashboard with invented jobs, best fit first](docs/dashboard.png)

The picture shows invented jobs scored against the invented person in `profile.example.toml`. The number grows with the fit. The line beside each job is 100 points long, split the way [the score](#how-a-job-is-scored) is split, and filled as far as the points were earned. Green always means you: your profile and the points you earned. Yellow means a date is close.

| Mark | Meaning |
|---|---|
| `nigeria` | In Nigeria |
| `open` | Remote, and Nigeria is allowed |
| `check` | Remote, but the advert is unclear or contradicts itself |
| `closed` | Remote, but limited to other places |
| `relocation` | On site in another country |

## How a job is scored

| Part | Points | Full marks when |
|---|---|---|
| Skills | 50 | You are strong in every skill the advert names. Optional ones count half |
| Experience | 25 | You have the years it asks for in that kind of role |
| Role | 10 | It is the first role on your list |
| Reach | 10 | Someone in Nigeria can take it |
| Degree | 5 | You hold the lowest degree it accepts, or it asks for none |

The rules are plain and use no AI, so the same advert and profile always get the same score. "Python, Go or Java" counts as one request that any of the three meets. Knowing PostgreSQL counts as knowing SQL, and the result says so. A job closed to Nigeria never passes 20. When an advert says too little, the skills part stays near the middle and the result is marked `low` certainty.

Each kind of role has its own years. Years in AI engineering do not count for a data scientist job unless your profile lists data science too. A job in a role that is not on your list can still be opened, but it earns nothing for experience or role, so it stays at 65 or below.

An advert can also ask for things rolematch does not know, such as SAP. They are listed as not recognised, so you can check them yourself. They count as half, which can lower a score but never raise it. Certainty becomes `low` when they are a third or more of what is asked, or when one of them is a certificate. The page gives the reason.

```
 61  Senior Backend Engineer (Python), Example 2 Ltd
     Has:  Python, REST APIs, FastAPI, Docker, PostgreSQL
     Gaps: Go, AWS, Kubernetes, Terraform, Kafka or RabbitMQ, Large language models (optional), RAG (optional)
     21/50 skills: You have 5 of the 12 skills named
     15/25 experience: Wants 5 years (stated in the advert), you have 3
     10/10 role: Number 1 on your list of roles
     10/10 reach: On site in Lagos
      5/5  degree: No degree is asked for
```

This example uses an invented advert and the invented person in `profile.example.toml`.

## How a draft is written

You keep a short list of true facts in `private/cv.toml`, such as "Built a payments API in Python". For each job, rolematch picks up to four that best show what the advert asks for and places them in a plain email and cover letter.

* Your facts are repeated as you wrote them. No AI is used for this version, so nothing can be invented.
* A skill you are still learning is called learning. A gap is never claimed, and is listed beside the draft so you can decide what to say.
* You can edit the text in the page, then save it as a draft or approve it. Nothing is sent.

`cv.example.toml` shows the format with an invented person.

### Written around the employer

The plain version is correct but reads like a form. Add a free key from [Google AI Studio](https://aistudio.google.com/apikey) on the Profile page, and every draft gets a button, **Write it for them**:

1. The employer's website is found from the address or link in the advert, and its first page and its About page are read. Only public https sites are read, their `robots.txt` is followed, and shared job sites and free email addresses are skipped. Without a site, the advert alone is used.
2. Gemini gets the advert, those words and your facts, skills, years and degrees. It does not get your name or contact details, which are added afterwards. Google may use what is sent on its free plan to improve its products.
3. Plain rules compare the answer with what Gemini was given. Numbers, skills, names and addresses found in none of it are sent back once to be corrected. What is left is listed beside the draft, with everything the text says about the employer.
4. You read it, change it and save it. Nothing is saved or sent by itself.

These rules catch invented details, not every wrong impression, so read each sentence as your own. If Gemini is busy or refuses, you keep the plain version. `ROLEMATCH_GEMINI_MODEL` chooses another model.

## How an advert is answered

rolematch looks for the part that says how to apply and picks out the address, who gets a copy, the subject line and what to attach. "Use the job title as subject" becomes the title of that job. An approved email can go straight from your Gmail, or open in your own email program for you to send.

It always shows the advert's own words beside what it understood. When it is unsure it gives no address, because a wrong one would send your CV to a stranger. It also warns when an advert mentions a payment, or uses a free email address instead of the company's own.

For jobs that use a form, keep your usual answers under **Answers for forms** on the Profile page. They appear beside the approved application, each with a copy button. Links to forms are never opened by rolematch.

## Connect your Gmail

This is optional. Without it, you send approved applications yourself.

1. With the Gmail account you apply with, open [Google's page for personal use](https://console.cloud.google.com/auth/overview/personal?apis=ws&clientType=web). It makes a sign in that works only for your own account, so Google has nothing to review.
2. Keep **Web application**, and under **Authorized redirect URIs** add `http://localhost:8000/gmail/connected`, or `https://your-address/gmail/connected` for a server. The Profile page shows the exact one.
3. Accept the terms, choose **Continue**, then **Download JSON**.
4. In rolematch, open **Profile**, add that file, choose **Connect Gmail** and tick both boxes at Google.
5. Add your CV as a PDF under **Your CVs**. You can add a different one for each kind of role.

An approved application then has a **Send from my Gmail** button that shows who it goes to and what is attached.

* rolematch never sees your password. It keeps a token in `private/gmail.json`, readable only by you. **Disconnect** ends it, and so does your Google Account.
* Before it asks Gmail to send, it saves that it is sending. A double click or a second tab cannot send the same application twice.
* If the connection breaks at the wrong moment, it says it is not certain and asks you to look in Sent. It never tries again by itself.

## How answers are found

While rolematch runs, it looks in your connected Gmail every 15 minutes for mail about jobs you applied to: in the same conversation, from the company's own address, or from a hiring system that names the company. Job alerts and newsletters are left out.

* A receipt such as "we have received your application" is written into the history by itself.
* Anything else waits for you. It says "This looks like an interview", shows the first words, and you choose what it is. A wrong guess about a no or an interview could cost you, so rolematch never decides.
* An email that could not be delivered is shown too, so a wrong address does not go unnoticed.
* An answer that mentions a payment is marked.

Only the sender, the subject and the first 700 characters are kept, in your own database. Other mail is not stored.

**The morning email** is off until you turn it on under **Your Gmail** on the Profile page. It goes from your own address to yourself, once a day after seven, and only when there is something to say: answers, follow ups, jobs about to close, and new matches of 70 or more.

## How an application is tracked

![Applications grouped by what they need next, with invented jobs](docs/applications.png)

1. **Draft.** Edit the words until they are right.
2. **Approved.** The words are locked. To change them, make it a draft again and approve it again.
3. **Applied.** It went from your Gmail, or you sent it yourself and say which day. It cannot be marked as sent without your approval first.
4. **Interview, offer, turned down or withdrawn.** You record each step, with a note if you want one. A wrong click can be taken back, and the history keeps every step.

Seven days after you apply, the dashboard says a follow up is due and suggests a short message. With Gmail connected, you can edit it and send it from there, in the same conversation. Saying you followed up sets the next reminder a week later. You can choose another day or turn the reminder off.

If the same application is open in two tabs, the older one cannot overwrite the newer one, and the words you typed are shown so you can keep them. Approving happens only in the browser. The API can read applications but has no way to approve one.

## Backups

Every day a copy of the database goes to `private/backups`, and the last seven are kept. **Download a backup** on the Profile page gives one file with your jobs, applications, profile and CVs. It never holds your key or the Gmail connection.

Bringing a backup in replaces what is there. All of it is checked first, so a wrong file changes nothing, and what was there stays in `private/backups` in case it was a mistake. With PostgreSQL, use the backups of that database instead.

## Where the jobs come from

| Site | How it is read | Shortest gap between visits |
|---|---|---|
| [MyJobMag](https://www.myjobmag.com) | Three public field pages, slowly. Its `robots.txt` is followed and each advert is opened once | 6 hours |
| [Jobicy](https://jobicy.com) | Its [public API](https://jobicy.com/jobs-rss-feed), worldwide and EMEA jobs only | 6 hours |
| [Remotive](https://remotive.com) | Its public API | 6 hours |

Every job keeps its original link and names the site it came from. The API needs a key because this is a personal tool, not a public job board.

## The API and single steps

`start.py` does the steps below for you. Run them yourself to work on the code or to run rolematch elsewhere. This way reads settings from the terminal, not from `.env`.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/rolematch
export ROLEMATCH_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
alembic upgrade head      # again after every update
python -m app.collect     # read the sites
python -m app.report      # see what was found
python -m app.match       # see the best matches and why
uvicorn app.main:app      # start the dashboard and the API
```

The API takes the same key. It is closed while signing in needs a code:

```bash
curl -H "Authorization: Bearer $ROLEMATCH_API_KEY" "localhost:8000/api/jobs?role=backend_engineer&reach=nigeria&reach=open"
```

| Endpoint | Returns |
|---|---|
| `GET /` | The dashboard. Asks for the key once, then remembers the browser for 7 days |
| `GET /health` | Whether the app and its database are up. No key needed |
| `GET /api/jobs` | Jobs still accepting applications, newest first. `closed` jobs appear only with `reach=closed`. Filters: `role`, `reach`, `q`, `include_expired`, `limit`, `offset` |
| `GET /api/jobs/{id}` | One job with its full description |
| `GET /api/matches` | Open jobs in the roles on your list with their scores, best first. Name another `role` to see it. Filters: `role`, `reach`, `min_score`, `limit`, `offset` |
| `GET /api/jobs/{id}/match` | The score for one job, with matches and gaps |
| `GET /api/jobs/{id}/draft` | An email and cover letter for one job, and what to check first |
| `GET /api/applications` | Your applications, follow ups first. Filters: `status`, `due=true` |
| `GET /api/applications/{id}` | One application with its text and history |
| `GET /api/sources` | When each site was last read, and any problem |

## Tests

```bash
pytest
```

Tests use invented adverts and never contact the sites. They run on SQLite by default. Set `TEST_DATABASE_URL` to an **empty** PostgreSQL database to include the tests for several runs at once. The tests erase that database. Set `ROLEMATCH_TEST_START=1` to also install and start a new copy with `start.py`, which needs the internet. GitHub does this on Linux, Windows and macOS for every pull request, and also builds and tries the container.

## Known limits

* Roles are chosen from the job title alone, so an unusual title can be missed.
* Scoring knows the skills listed in `app/skills.py`. Other requirements are noticed only when they are written as names, such as SAP or Salesforce. Plain words such as "welding" are missed, as are some names in lines where most words have capitals. Now and then an ordinary phrase with capitals is listed by mistake.
* The scoring rules were tested on invented adverts written in the style of real ones, not yet on a large set of real adverts.
* A score is a guide to what to read first, not a forecast of being hired.
* How to apply is read by rules, so an unusual wording can be missed. Check the address and subject before you send.
* The location rules read English phrases. When unsure they say `check`, not `open`.
* Changing a rule about roles or location affects new jobs only. Jobs already stored keep their mark, except that `alembic upgrade head` moves stored data scientist jobs to their own role. Changes to scoring apply to every job at once.
* The first page after a restart is slow with many jobs, because every advert is read again. With 1,500 long invented adverts it took about 6 seconds, then about 0.1.
* Without a Gemini key, drafts are plain and follow one pattern. Add a line about why you want that job before you send one.
* Writing with Gemini has been tested against a pretend Gemini and pretend websites, not yet with a real key.
* The job sites are read only while rolematch runs. A site that refuses or breaks is left alone for its full gap. When your computer had no internet, it tries again after 10 minutes.
* Running by itself on your own computer is made for Windows.
* `start.py` opens the dashboard on this computer only. To open it on your phone, put it on a server.
* What an answer looks like is judged by English phrases, so an unusual one is only called an answer.
* Mail about an application that names neither the company nor its address is not found.
* Each job has at most one application.
* The dashboard is for one person. It has one key and no accounts.

## Privacy

CVs, contact details and API keys stay out of this repository. Your profile lives in `private/`, which git ignores, or on the volume of your own server. It holds only roles, years, skills and degree, and a file with anything else in it is refused. The facts for drafts, with your name and contact details, live beside it in `private/cv.toml`, with your CVs in `private/cvs`, the Gmail token in `private/gmail.json` and the Gemini key, if you add one, in `private/gemini.json`. Scores are worked out when asked for and never stored.

Applications you save are stored in your own database, with the name and contact details written in them. Choose a database only you can open.

The browser cookie holds a signed end date, not the key. Signing out clears it from that browser, and changing the key ends every session. Away from your own computer the cookie needs HTTPS. The pages load nothing from other sites and work without scripts. The one script is rolematch's own, and only adds the copy buttons.

## License

MIT. The typefaces, Fahkwang and Radio Canada, are under the SIL Open Font License, kept beside them in `app/static/fonts`.
