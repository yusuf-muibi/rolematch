import pytest

from app.reach import nigerian_board_reach, remote_reach
from app.roles import role_for, years_from
from app.text import key, plain


@pytest.mark.parametrize("title, role", [
    ("Backend Engineer", "backend_engineer"),
    ("Senior Back-end Developer (Python)", "backend_engineer"),
    ("Back-End/API Engineer", "backend_engineer"),
    ("Software Engineer II", "backend_engineer"),
    ("Assistant Programmer", "backend_engineer"),
    ("Full-Stack Developer", "backend_engineer"),
    ("AI Engineer", "ai_engineer"),
    ("Machine Learning Engineer", "ai_engineer"),
    ("Software Engineer, AI Platform", "ai_engineer"),
    ("Data Scientist", "data_scientist"),
    ("Senior Data Scientist, NLP", "data_scientist"),
    ("AI/ML Data Scientist", "data_scientist"),
    ("Data Science Engineer", "data_scientist"),
    ("AI Engineer / Data Scientist", "ai_engineer"),
    ("Machine Learning Engineer, Data Science", "ai_engineer"),
    ("Machine Learning Scientist", "ai_engineer"),
    ("Data Science Tutor", None),
    ("Data Analyst", "data_analyst"),
    ("Power BI Developer", "data_analyst"),
    ("Business Intelligence Analyst", "data_analyst"),
    ("Business Analyst", "business_analyst"),
    ("Systems Analyst II", "business_analyst"),
    ("IT Business Systems Analyst", "business_analyst"),
    ("Technical Project Manager", "project_manager"),
    ("Project Coordinator", "project_manager"),
    ("Coordinator - Scrum Master", "project_manager"),
    ("Programme Manager", "project_manager"),
    ("I.T Business Analyst", "business_analyst"),
    ("Business / Data Analyst", "data_analyst"),
    ("Data & Knowledge Management Analyst", "data_analyst"),
    ("AI Operations & Observability Specialist", "ai_engineer"),
    ("Professor - Software Engineering", None),
    ("Android Developer - AI Finance Agent", None),
    ("AI Video Editor", None),
    ("Support Services Analyst III", None),
    ("Construction Project Manager", None),
    ("Site Project Coordinator", None),
    ("Front-end Software Engineer", "frontend_engineer"),
    ("Frontend Developer (React)", "frontend_engineer"),
    ("Software Engineer, Front End", "frontend_engineer"),
    ("Frontend Tech Lead", "frontend_engineer"),
    ("React.js Developer", "frontend_engineer"),
    ("Next.js Engineer", "frontend_engineer"),
    ("Web Developer", "frontend_engineer"),
    ("WordPress Developer", "frontend_engineer"),
    ("Web and Mobile App Developer", "frontend_engineer"),
    ("UI/UX Developer", "frontend_engineer"),
    ("Full Stack Web Developer", "backend_engineer"),
    ("Front End / Full Stack Developer", "backend_engineer"),
    ("Frontend/Backend Engineer", "backend_engineer"),
    ("Python/Django Web Developer", "backend_engineer"),
    ("Node.js Developer", "backend_engineer"),
    ("React Native Developer", None),
    ("Mobile UI Developer", None),
    ("UI/UX Designer", None),
    ("Web Content Developer", None),
    ("Web Development Instructor", None),
    ("Front End Supervisor", None),
    ("Front End Engineering Design (FEED) Engineer", None),
    ("Analog Front-End Engineer", None),
    ("Sales Business Analyst", None),
    ("Manager, Relationship, Ecosystems- South", None),
    ("HR & Payroll Consultant", None),
    ("Email Marketing Specialist", None),
    ("Maintenance Engineer", None),
    ("Mathematics Tutor", None),
    ("", None),
])
def test_role_for(title, role):
    assert role_for(title) == role


@pytest.mark.parametrize("text, years", [
    ("7 - 10 years", (7, 10)), ("2 - years", (2, None)), ("", (None, None)),
    ("10 - 3 years", (10, None)), ("Since 2019", (None, None)),
])
def test_years(text, years):
    assert years_from(text) == years


@pytest.mark.parametrize("location, description, reach", [
    ("Nigeria", "", "open"),
    ("Worldwide", "", "open"),
    ("Anywhere", "", "open"),
    ("Europe, Africa", "", "open"),
    ("USA, Canada, South Africa, Morocco, Europe, APAC", "", "closed"),
    ("South Africa, Africa", "", "open"),
    ("USA", "", "closed"),
    ("EMEA", "", "check"),
    ("", "", "check"),
    ("Worldwide except Nigeria", "", "check"),
    ("Anywhere", "Applicants must be based in the United States.", "check"),
    ("", "You must be authorized to work in the US.", "closed"),
    ("USA", "We hire in Kenya and Nigeria", "closed"),
])
def test_remote_reach(location, description, reach):
    assert remote_reach(location, description)[0] == reach


@pytest.mark.parametrize("location, hours, reach", [
    ("Lagos", "Full Time", "nigeria"),
    ("Lagos", "Full Time , Remote", "nigeria"),
    ("", "Full Time , Remote", "open"),
    ("", "Full Time", "nigeria"),
    ("All", "Full Time", "nigeria"),
    ("Ghana", "Full Time", "relocation"),
    ("UK", "Remote", "closed"),
])
def test_nigerian_board(location, hours, reach):
    assert nigerian_board_reach(location, hours)[0] == reach


def test_plain_drops_scripts_and_keeps_lines():
    text = plain("<p>Hello&nbsp;<b>you</b></p><script>alert(1)</script><ul><li>One</li><li>Two &amp; 3</li></ul>")
    assert text == "Hello you\n\nOne\n\nTwo & 3"


def test_key_keeps_language_names_apart():
    assert len({key("C Developer"), key("C++ Developer"), key("C# Developer")}) == 3
    assert key("Procter & Gamble") == key("Procter and  GAMBLE")
