from pathlib import Path

import pytest

from app.advert import Need, read_advert
from app.match import main, rank, score
from app.models import Job
from app.profile import Profile, ProfileError, in_words, load_profile
from app.skills import IMPLIES, SKILLS, skills_in

PROFILE = dict(
    degree="bachelor",
    roles=[{"name": "backend_engineer", "years": 3}, {"name": "data_analyst", "years": 1}],
    skills={"python": "strong", "FastAPI": "strong", "PostgreSQL": "working", "Docker": "working", "Git": "strong"},
)
BACKEND = """About the company
We have over 20 years of experience serving banks.

Requirements
Minimum of 5 (five) years experience in backend development
BSc or HND in Computer Science or a related field
Strong Python and SQL
Experience with FastAPI, Django or Flask
Good knowledge of Docker, Git and AWS

Nice to have
Kafka
An MSc

Benefits
Health cover for the rest of your family. Go home early on Fridays."""


@pytest.fixture
def profile():
    return Profile(**PROFILE)


def job(**changes):
    return Job(**{**dict(title="Backend Engineer", company="Example Ltd", role="backend_engineer", reach="open",
                         reach_reason="Location: Worldwide", description=BACKEND, years_min=None), **changes})


def part(match, name):
    return next(p for p in match.parts if p.name == name)


# Reading adverts

def test_reads_a_whole_advert():
    advert = read_advert("Backend Engineer", BACKEND)
    assert (advert.years, advert.degree) == (5, "bachelor")
    assert {n.label for n in advert.needs if n.required} == {
        "Python", "SQL", "Django or FastAPI or Flask", "Docker", "Git", "AWS"}
    assert {n.label for n in advert.needs if not n.required} == {"Kafka"}


@pytest.mark.parametrize("line, found", [
    ("You will excel in this fast role and take a rest", []),
    ("Excel in a busy team", []),
    ("Advanced Excel and Power BI", ["Excel", "Power BI"]),
    ("Go and speak to the customers, then go live", []),
    ("Services written in Go, Java and C++", ["Go", "Java", "C++"]),
    ("Python/Go", ["Python", "Go"]),
    ("Go, PostgreSQL and Docker", ["Go", "PostgreSQL", "Docker"]),
    ("* Go/Rust", ["Go", "Rust"]),
    ("Go to market planning", []),
    ("Lead our R&D and HR teams", []),
    ("Python, R or SQL", ["Python", "R", "SQL"]),
    ("JavaScript", ["JavaScript"]),
    ("HTML5/CSS3", ["HTML", "CSS"]),
    ("Tailwind CSS", ["Tailwind CSS"]),
    ("React, Vue and Redux", ["React", "Vue", "Redux"]),
    ("Responsive web design and WCAG", ["Responsive design", "Web accessibility"]),
    ("Be responsive to customers of our SaaS product", []),
    ("Bootstrap a new team", []),
    ("Services in Go (preferred)", ["Go"]),
    ("Experience with Go", ["Go"]),
    ("We go live in Go-based services", ["Go"]),
    ("Take it with Go to market plans", []),
    ("React, Node, Next", ["React", "Node.js", "Next.js"]),
    ("Next steps for each Node in the cluster", []),
    ("DevOps culture and HashiCorp Vault", ["DevOps", "Vault"]),
    ("Bootstrap, Sass", ["Bootstrap", "Sass"]),
    ("RESTful services with PostgreSQL", ["REST APIs", "PostgreSQL"]),
    ("MS SQL Server", ["SQL Server"]),
    ("SQL Server and strong SQL", ["SQL Server", "SQL"]),
    ("React to changes with spark", []),
    ("Knowledge of ASP.NET", ["C#"]),
    ("ITIL v4 and monitoring tools", ["ITIL", "Monitoring"]),
    ("Monitoring tools: Prometheus, Grafana and Datadog", ["Prometheus", "Grafana", "Datadog"]),
    ("Monitoring and evaluation of projects", []),
    ("GA4 and Google Tag Manager", ["Google Analytics", "Google Tag Manager"]),
    ("Web analytics", ["Web analytics"]),
    ("Google Analytics 4", ["Google Analytics"]),
    ("The amplitude of the signal", []),
    ("Stakeholder engagement and requirements gathering", ["Stakeholder management", "Requirements gathering"]),
])
def test_skill_words(line, found):
    assert sorted(skills_in(line)) == sorted(found)


@pytest.mark.parametrize("line, years", [
    ("5+ years of experience", 5),
    ("3 - 5 years' experience in a similar role", 3),
    ("At least two years working with data", 2),
    ("Minimum of five (5) years post NYSC experience", 5),
    ("4 years experience overall. 2 years experience with Python", 4),
    ("We have 12 years of experience", None),
    ("Our company brings 10 years of experience", None),
    ("A company with 40 years of experience", None),
    ("A two year contract", None),
    ("8 years of experience is a plus", None),
    ("We are seeking someone with a minimum of 7 years' experience, 3 of which leading people", 7),
    ("We are a team of 200 with 15 years of experience", None),
    ("You have 3 to 5 years in software", 3),
    ("4 years of experience, ideally with Python", 4),
])
def test_years(line, years):
    assert read_advert("Backend Engineer", line).years == years


def test_years_from_the_site_win_and_titles_are_a_last_resort():
    assert read_advert("Senior Engineer", "7 years experience", 3).years == 3
    assert read_advert("Senior Engineer", "7 years experience").years == 7
    assert read_advert("Senior Engineer", "").years == 5
    assert "guessed" in read_advert("Senior Engineer", "").years_reason
    assert read_advert("Graduate Data Analyst", "").years == 0


@pytest.mark.parametrize("text, degree", [
    ("BSc/HND in Accounting", "bachelor"), ("Bachelor's or Master's degree", "bachelor"),
    ("Master's degree in Statistics", "master"), ("MBA is an added advantage", None),
    ("OND, HND or BSc", "diploma"), ("Scrum Master with master data skills", None), ("", None),
])
def test_degree(text, degree):
    assert read_advert("Analyst", text).degree == degree


def test_wishes_are_not_requirements():
    advert = read_advert("Engineer", "Python is required. Kafka is a plus.\nPreferred skills:\nRedis\nRequirements:\nDocker")
    assert advert.needs == (Need(("Python",), True), Need(("Docker",), True),
                            Need(("Kafka",), False), Need(("Redis",), False))


def test_bonus_lines_stay_optional_and_benefits_are_ignored():
    advert = read_advert("Engineer", "Requirements\nPython\nBONUS POINTS\nExperience with LLMs and RAG\n"
                                     "BENEFITS\nA budget for learning\nYour profile\nDocker")
    assert [(n.label, n.required) for n in advert.needs] == [
        ("Python", True), ("Docker", True), ("Large language models", False), ("RAG", False)]


@pytest.mark.parametrize("line, needs", [
    ("Relational databases (PostgreSQL, MySQL)", ["MySQL or PostgreSQL"]),
    ("At least one cloud: AWS, Azure", ["AWS or Azure"]),
    ("BSc in Statistics or Mathematics, and SQL", ["SQL"]),
    ("Python, Go and CI/CD", ["Python", "Go", "CI/CD"]),
    ("sql; python or r is an advantage; jira", ["SQL", "Jira", "Python"]),
])
def test_choices(line, needs):
    assert [n.label for n in read_advert("Engineer", line).needs] == needs


def test_a_choice_is_one_need_unless_one_is_asked_for_anyway():
    assert [n.label for n in read_advert("Engineer", "Python, Go or Java").needs] == ["Go or Java or Python"]
    assert [n.label for n in read_advert("Python Engineer", "Python, Go or Java").needs] == ["Python"]


def test_every_implied_skill_exists():
    assert {s for name, others in IMPLIES.items() for s in (name, *others)} <= set(SKILLS)


# Scoring

def test_explains_matches_and_gaps(profile):
    match = score(job(), profile)
    assert {m.skill: (m.level, m.shown_by) for m in match.matches} == {
        "Python": ("strong", "Python"), "SQL": ("working", "PostgreSQL"), "FastAPI": ("strong", "FastAPI"),
        "Docker": ("working", "Docker"), "Git": ("strong", "Git")}
    assert [(g.skill, g.required) for g in match.gaps] == [("AWS", True), ("Kafka", False)]
    # 4.6 of 6.5 skills, 3 of 5 years, first choice, open to Nigeria, degree held
    assert [(p.name, p.points) for p in match.parts] == [
        ("skills", 35), ("experience", 15), ("role", 10), ("reach", 10), ("degree", 5)]
    assert match.score == 75 and match.certainty == "good"


def test_points_always_add_up_to_100_at_most(profile):
    best = score(job(description="Python, Git, REST and FastAPI\n2 years experience"), profile)
    assert sum(p.out_of for p in best.parts) == 100
    assert best.score == 100


def test_jobs_closed_to_nigeria_stay_at_the_bottom(profile):
    match = score(job(reach="closed", reach_reason="Limited to: USA"), profile)
    assert match.score == 20
    assert "Nigeria" in match.warnings[0]


def test_thin_adverts_stay_near_the_middle_and_say_so(profile):
    nothing = score(job(description="Join us"), profile)
    assert part(nothing, "skills").points == 25
    assert nothing.certainty == "low"
    one = score(job(description="Python"), profile)
    assert 25 < part(one, "skills").points < 35


def test_unwanted_role_and_long_experience(profile):
    other = score(job(role="project_manager"), profile)
    assert part(other, "role").points == part(other, "experience").points == 0
    assert "twice" in score(job(years_min=8), profile).warnings[0]
    assert part(score(job(role="data_analyst"), profile), "role").points == 9


def test_better_profile_never_scores_lower(profile):
    better = Profile(**{**PROFILE, "skills": {**PROFILE["skills"], "AWS": "strong", "PostgreSQL": "strong"}})
    assert score(job(), better).score > score(job(), profile).score


def test_rank_puts_the_best_first(profile):
    jobs = [job(title="Java Developer", description="Java, Spring Boot, Oracle database, Kafka\n9 years experience"), job()]
    assert [j.title for j, _ in rank(jobs, profile)] == ["Backend Engineer", "Java Developer"]


# What rolematch does not know

@pytest.mark.parametrize("line, unknown", [
    ("SAP, Salesforce and HubSpot", ["SAP", "Salesforce", "HubSpot"]),
    ("Salesforce, HubSpot or Zoho", ["Salesforce or HubSpot or Zoho"]),
    ("Experience with ERP systems such as SAP or Odoo", ["SAP or Odoo"]),
    ("Experience with Siebel CRM and Oracle Fusion", ["Siebel CRM", "Oracle Fusion"]),
    ("Understanding of TCP/IP and ISO 27001", ["TCP/IP", "ISO 27001"]),
    ("CISSP certification is required", ["CISSP certification"]),
    ("AWS certification", ["AWS certification"]),
    ("AWS Certified Solutions Architect", ["AWS Certified Solutions Architect"]),
    ("Certified Information Systems Auditor (CISA)", ["Certified Information Systems Auditor"]),
    ("BSc in Computer Science and knowledge of SAP", ["SAP"]),
    # Known, or part of something known
    ("ITIL certification", []), ("ITIL v4 Foundation certification", []), ("PMP or CISM certification", []), ("Familiarity with Jira, ClickUp or similar", []),
    ("AWS (EC2, S3, Lambda) and Apache Kafka", []), ("Java 17", []),
    # Capitals that name no skill
    ("Strong Problem Solving Skills", []), ("STRONG COMMUNICATION SKILLS", []), ("Relevant Certifications", []),
    ("Communication, Leadership and Teamwork", []), ("BSc/HND in Accounting or a related field", []),
    ("Must reside in Lekki", []), ("Strong communication in English", []), ("Must have completed NYSC", []),
    ("SAP is a plus", []),
    # From real adverts, where these were wrongly listed
    ("Knowledge & Competencies", []), ("We are an Equal Opportunity Employer", []), ("Comfortable with NSFW content and GPU workloads", []),
    ("Experience with AI-native products and Artificial Intelligence", []), ("Read the Global Candidate Privacy Notice", []),
])
def test_names_that_are_not_recognised(line, unknown):
    assert list(read_advert("Engineer", "Requirements\n" + line).unknown) == unknown


def test_only_what_is_asked_of_the_applicant_can_be_unknown():
    text = ("Globex sells to Initech and Umbrella.\nWe have experience with SAP.\nYou need experience with Siebel.\n"
            "Responsibilities\nReport to the Tooling Board\nBenefits\nKnowledge of Pilates")
    assert read_advert("Engineer", text).unknown == ("Siebel",)


def test_a_required_certificate_and_tools_are_no_longer_missed(profile):
    """An advert like this once scored as a good match, because it seemed to ask only for Python and Git."""
    known = "Python, Git, FastAPI and Docker\n3 years of experience"
    plain = score(job(description=known), profile)
    asked = score(job(description=known + "\nITIL certification\nPrometheus and Grafana"), profile)
    assert [g.skill for g in asked.gaps] == ["ITIL", "Prometheus", "Grafana"]
    assert asked.score <= plain.score - 15


def test_unknown_requirements_lower_the_score_and_the_certainty(profile):
    known = "Requirements\nPython, Git, FastAPI and Docker\n3 years of experience"
    plain = score(job(description=known), profile)
    asked = score(job(description=known + "\nSAP, Salesforce and HubSpot"), profile)
    assert plain.certainty == "good" and plain.doubts == plain.unknown == []
    assert asked.unknown == ["SAP", "Salesforce", "HubSpot"]
    assert asked.certainty == "low" and "not known to rolematch" in asked.doubts[0]
    assert asked.score < plain.score and "3 more not recognised" in part(asked, "skills").reason


def test_one_unknown_tool_among_many_is_shown_but_does_not_cast_doubt(profile):
    match = score(job(description="Requirements\nPython, Git, FastAPI and Docker\nSAP\n3 years of experience"), profile)
    assert (match.unknown, match.certainty) == (["SAP"], "good")


def test_an_unknown_certificate_always_casts_doubt(profile):
    known = "Requirements\nPython, Git, FastAPI, Docker, SQL and Kafka\n3 years of experience\n"
    match = score(job(description=known + "CISSP certification"), profile)
    assert match.certainty == "low" and "CISSP certification" in match.doubts[0]


def test_unknown_requirements_never_lift_a_score(profile):
    poor = "Requirements\nJava, Kafka, AWS and Terraform\n3 years of experience"
    assert score(job(description=poor + "\nSAP, Salesforce"), profile).score == score(job(description=poor), profile).score


def test_the_employers_name_and_place_are_not_requirements(profile):
    text = "Requirements\nExperience with Globex Pay in Epe\nExperience with Siebel"
    assert score(job(company="Globex Pay Ltd", location="Epe", description=text), profile).unknown == ["Siebel"]


def test_ai_years_do_not_count_as_data_science_years():
    person = Profile(**{**PROFILE, "roles": [{"name": "ai_engineer", "years": 4}]})
    match = score(job(title="Data Scientist", role="data_scientist", years_min=4), person)
    assert part(match, "experience").points == part(match, "role").points == 0
    both = Profile(**{**PROFILE, "roles": [{"name": "ai_engineer", "years": 4}, {"name": "data_scientist", "years": 1}]})
    assert "you have 1" in part(score(job(role="data_scientist", years_min=4), both), "experience").reason


# The profile file

def test_example_profile_is_valid():
    assert load_profile("profile.example.toml").skills["Python"] == "strong"


@pytest.mark.parametrize("change", [
    {"phone": "0800 SECRET"}, {"degree": "SECRET"}, {"skills": {"SECRET": "strong"}}, {"skills": {}},
    {"roles": [{"name": "SECRET", "years": 1}]}, {"roles": [{"name": "data_analyst", "years": 1}] * 2},
    {"skills": {"python": "strong", "Python": "working"}},
])
def test_bad_profile_is_explained_without_quoting_it(tmp_path, monkeypatch, change):
    monkeypatch.setattr("app.profile.tomllib.loads", lambda text: {**PROFILE, **change})
    file = tmp_path / "p.toml"
    file.write_text("")
    with pytest.raises(ProfileError) as error:
        load_profile(file)
    assert "SECRET" not in str(error.value)


@pytest.mark.parametrize("years, words", [
    (0, "less than a year"), (0.5, "less than a year"), (0.8, "almost a year"), (1, "1 year"), (1.5, "more than a year"),
    (1.9, "almost 2 years"), (2, "2 years"), (2.5, "more than 2 years"), (3.5, "more than 3 years"), (3.75, "almost 4 years"),
])
def test_years_are_said_as_people_say_them(years, words):
    assert in_words(years) == words


def test_missing_or_broken_profile(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ROLEMATCH_PROFILE", str(tmp_path / "none.toml"))
    assert main([]) == 1
    assert "Profile page" in capsys.readouterr().out
    (tmp_path / "bad.toml").write_text("not toml at all")
    with pytest.raises(ProfileError, match="right form: look at line 1"):
        load_profile(tmp_path / "bad.toml")


def test_private_profile_is_ignored_by_git():
    assert {"private/", "profile.toml"} <= set(Path(".gitignore").read_text().split())
