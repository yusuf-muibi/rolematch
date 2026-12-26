"""Writing around one employer. Gemini and the employers' sites are pretend ones, so nothing leaves this computer."""
import json

import httpx
import pytest
from sqlalchemy.orm import Session

from app import employer, gemini, writer
from app.how_to_apply import how_to_apply
from app.models import Application, Job
from tests.test_collect import raw
from tests.test_web import add, visitor, web  # noqa: F401

KEY = "a-pretend-key-for-tests-only"
GOOD = {"email": ["I am applying for the Web Developer role, which keeps the booking pages working.",
                  "At Example Pay I built a payments API in Python and FastAPI that handles 2,000 orders a day.", "I would like to talk about it."],
        "cover_letter": ["The Web Developer role keeps the booking pages working.", "I built a payments API in Python that handles 2,000 orders a day."],
        "about_them": ["They run a booking site for clinics"]}
HOME = ('<html><head><meta name="description" content="Example Org helps small clinics take bookings by phone and online."></head><body><nav><p>A menu with quite a '
        'few words in it</p></nav><p>We answer for two hundred clinics in five states.</p><a href="/who-we-are">Who we are</a><script>var a = "not for reading at all";</script></body></html>')
ABOUT = "<p>We started with one clinic and one phone line in Ibadan.</p>"


class FakeGemini:
    def __init__(self):
        self.answers, self.asked, self.status = [], [], {}

    def __call__(self, request):
        assert request.headers["x-goog-api-key"] == KEY and KEY not in str(request.url)
        model = request.url.path.split("/models/")[1].split(":")[0]
        if status := self.status.get(model) or self.status.get("*"):
            details = [{"reason": "API_KEY_INVALID"}] if status == 400 else []
            return httpx.Response(status, json={"error": {"message": "no", "details": details}})
        if request.method == "GET":
            return httpx.Response(200, json={"name": model})
        self.asked.append((model, json.loads(request.content)["contents"][0]["parts"][0]["text"]))
        answer = self.answers.pop(0) if self.answers else GOOD
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "hmm", "thought": True}, {"text": text}]}}]})


@pytest.fixture
def google(monkeypatch, tmp_path):
    fake = FakeGemini()
    monkeypatch.setenv("ROLEMATCH_GEMINI", str(tmp_path / "private" / "gemini.json"))
    monkeypatch.setenv("ROLEMATCH_CV", "cv.example.toml")
    monkeypatch.setattr(gemini, "make_http", lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    return fake


@pytest.fixture
def sites(monkeypatch):
    """{address: answer}. Anything else is not found."""
    pages, asked = {}, []

    def answer(request):
        asked.append(str(request.url))
        found = pages.get(str(request.url), 404)
        if isinstance(found, int):
            return httpx.Response(found)
        return httpx.Response(302, headers={"location": found[1:]}) if found.startswith(">") else httpx.Response(200, text=found)
    monkeypatch.setattr(employer, "make_http", lambda: httpx.Client(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(employer, "_seen", {})
    monkeypatch.setattr(employer.look_up, "__defaults__", (lambda response: "inside" not in response.request.url.host,))
    return pages, asked


@pytest.fixture
def number(web, add, engine, google, sites):  # noqa: F811
    add(raw(title="Web Developer", company="Example Org", description="Keep the booking pages working. Python and Git. Tableau is a plus.",
            apply_text="Send your CV to jobs@example.org using the job title as subject"))
    with Session(engine) as session:
        return session.query(Job).one().id


# The key

def test_adding_and_removing_the_key(web, google):  # noqa: F811
    assert "may be used to improve its products" in web.get("/profile").text
    assert web.post("/gemini", data={"key": f" {KEY}\n"}).headers["location"] == "/profile?saved=gemini"
    page = web.get("/profile?saved=gemini").text
    assert "Your key is saved" in page and KEY not in page
    web.post("/gemini/remove")
    assert gemini.key() == "" and "Add the key" in web.get("/profile").text


@pytest.mark.parametrize("key, status, says", [("two words", None, "does not look like a key"), ("", None, "does not look like a key"), (KEY, 400, "does not accept that key"),
                                               (KEY, 403, "may not use Gemini"), (KEY, 429, "had enough for now"), (KEY, 503, "busy")])
def test_a_key_that_does_not_work_is_not_kept(web, google, key, status, says):  # noqa: F811
    google.status = {"*": status} if status else {}
    answer = web.post("/gemini", data={"key": key})
    assert answer.status_code == 422 and says in answer.text and gemini.key() == ""


# The employer's own words

@pytest.mark.parametrize("words, site", [
    ("Send your CV to careers@example.org", "example.org"), ("Send your CV to someone@gmail.com", ""), ("Go to Example on careers.example.com to apply", "example.com"),
    ("Go to Example on docs.google.com to apply", ""), ("Go to Example on boards.greenhouse.io to apply", ""), ("", "")])
def test_which_site_is_theirs(words, site):
    assert employer.site_in(how_to_apply("X", section=words)) == site


def test_their_own_words_without_menus(sites):
    pages, asked = sites
    pages.update({"https://example.org/": HOME, "https://example.org/who-we-are": ABOUT})
    said = employer.look_up("example.org").said
    assert "one phone line in Ibadan" in said and "small clinics take bookings" in said and "two hundred clinics" in said
    assert "menu" not in said and "not for reading" not in said
    before = len(asked)
    assert employer.look_up("example.org").said == said and len(asked) == before  # once a day is enough


@pytest.mark.parametrize("pages", [
    {}, {"https://example.org/": 500}, {"https://example.org/": "<p>Hi</p>"}, {"https://example.org/": ">http://example.org/plain"},
    {"https://example.org/": ">https://inside.example.org/", "https://inside.example.org/": HOME}, {"https://example.org/": ">https://example.org/"},
    {"https://example.org/": ">https://example.org:8443/", "https://example.org:8443/": HOME},
    {"https://example.org/": HOME, "https://example.org/robots.txt": "User-agent: *\nDisallow: /"}, {"https://example.org/": "a" * (employer.LARGEST + 1)}])
def test_sites_that_are_left_alone(sites, pages):
    sites[0].update(pages)
    assert employer.look_up("example.org") == employer.Employer()


@pytest.mark.parametrize("place, public", [("93.184.216.34", True), ("127.0.0.1", False), ("10.0.0.5", False), ("169.254.169.254", False), ("::1", False), ("fe80::1%eth0", False)])
def test_addresses_inside_a_network_are_refused(place, public):
    class Stream:
        def get_extra_info(self, name):
            return (place, 443)
    assert employer._public(httpx.Response(200, extensions={"network_stream": Stream()})) is public
    assert not employer._public(httpx.Response(200))


# Writing

def write(web, number):  # noqa: F811
    web.post("/gemini", data={"key": KEY})
    return web.post(f"/jobs/{number}/write")


def test_offered_only_with_a_key(web, number):  # noqa: F811
    assert "Add a free Gemini key" in web.get(f"/jobs/{number}/draft").text
    web.post("/gemini", data={"key": KEY})
    assert f'action="/jobs/{number}/write"' in web.get(f"/jobs/{number}/draft").text


def test_written_from_the_advert_their_site_and_the_facts(web, number, google, sites, engine):  # noqa: F811
    sites[0].update({"https://example.org/": HOME})
    page = write(web, number).text
    model, prompt = google.asked[0]
    assert model == gemini.MODELS[0] and len(google.asked) == 1
    assert "small clinics take bookings" in prompt and "Keep the booking pages working" in prompt and "payments API" in prompt
    assert "Ada Example" not in prompt and "ada@example.com" not in prompt  # who the user is stays here
    assert "which keeps the booking pages working" in page and "Dear Hiring Team," in page and "Ada Example\nada@example.com" in page
    assert 'name="send_to" value="jobs@example.org"' in page and 'name="subject" value="Web Developer"' in page
    assert "your facts, the advert and example.org. Read every sentence" in page and "They run a booking site for clinics." in page
    with Session(engine) as session:
        assert session.query(Application).count() == 0  # shown, not saved


def test_what_nothing_supports_is_sent_back_once_and_then_pointed_out(web, number, google):  # noqa: F811
    bad = {**GOOD, "email": ["Dear Sir,", "I raised sales by 40% at Globex – and I know Kafka.", "Write to me at evil@example.net", "Kind regards, [name]"]}
    google.answers = [bad, bad]
    page = write(web, number).text
    assert len(google.asked) == 2 and "Your last answer had these faults" in google.asked[1][1] and "40" in google.asked[1][1]
    for words in ("not in your facts or the advert: 40", "names Kafka", "Globex", "not one of yours: evil@example.net"):
        assert words in page
    assert "Dear Sir" not in page and "Globex, and I know" in page and "[name]" not in page


def test_a_better_second_answer_is_used(web, number, google):  # noqa: F811
    google.answers = [{**GOOD, "email": ["I led 90 people."]}, GOOD]
    page = write(web, number).text
    assert "90 people" not in page and "2,000 orders" in page and "These numbers" not in page


def test_the_second_model_answers_when_the_first_is_busy(web, number, google):  # noqa: F811
    google.status = {gemini.MODELS[0]: 429}
    assert "which keeps the booking pages working" in write(web, number).text and google.asked[0][0] == gemini.MODELS[1]


@pytest.mark.parametrize("answer", ["not json", "[]", {"email": [], "cover_letter": []}])
def test_a_useless_answer_leaves_the_plain_version(web, number, google, answer):  # noqa: F811
    google.answers = [answer] * 4
    page = write(web, number)
    assert page.status_code == 502 and "The plain version is below." in page.text and "In my work as" in page.text


def test_a_saved_draft_can_be_written_again_and_an_approved_one_cannot(web, number, google, engine):  # noqa: F811
    saved = web.post(f"/jobs/{number}/draft", data={"send_to": "me@example.com", "subject": "Mine", "email": "Old words"}).headers["location"]
    page = write(web, number).text
    assert "New words, not saved yet" in page and "which keeps the booking pages working" in page and 'value="me@example.com"' in page
    assert "Old words" in web.get(saved).text  # still what is saved
    with Session(engine) as session:
        version = session.query(Application).one().version
    web.post(f"{saved}/text", data={"version": version, "subject": "Mine", "email": "Old words", "approve": "yes"})
    assert web.post(f"/jobs/{number}/write").headers["location"] == saved


def test_only_for_someone_signed_in(visitor, google):  # noqa: F811
    assert visitor.post("/jobs/1/write").status_code in (303, 401) and visitor.post("/gemini", data={"key": KEY}).status_code in (303, 401)
    assert gemini.key() == ""


def test_dashes_and_marks_are_tidied():
    assert writer._tidy(["**One** — two", "- three - four", "Kind regards,\nAda", "", 5]) == ["One, two", "three, four", "5"]
