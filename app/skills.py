"""The skills rolematch can recognise in an advert, and the words adverts use for them.

Most patterns ignore case. Those listed in EXACT_CASE are ordinary English words in
lower case ("go", "rest", "excel"), so for them capital letters matter."""
import re

# name: (kind, pattern). Skills of one kind can stand in for each other when an advert
# offers a choice, such as "Python, Go or Java".
SKILLS = {
    "Python": ("language", r"\bpython\b"),
    "Java": ("language", r"\bjava\b"),
    "JavaScript": ("language", r"\bjavascript\b|\bjs\b"),
    "TypeScript": ("language", r"\btypescript\b"),
    "Go": ("language", r"\b[Gg]olang\b|^\W*Go\b(?=\s*[,/])|(?<=[\w,/(] )Go\b(?=\s*[,/);.]|\s+(?:or|and|developer|engineer|programming|services?)\b|$)|(?<=/)Go\b"),
    "C#": ("language", r"\bc#|\.net\b"),
    "C++": ("language", r"\bc\+\+"),
    "PHP": ("language", r"\bphp\b|\blaravel\b"),
    "Ruby": ("language", r"\bruby\b"),
    "Rust": ("language", r"\bRust\b"),
    "Kotlin": ("language", r"\bkotlin\b"),
    "Scala": ("language", r"\bScala\b"),
    "R": ("language", r"(?<=, )R\b(?!\s?&)|(?<=/)R\b(?!\s?&)|(?<=or )R\b(?!\s?&)|(?<=and )R\b(?!\s?&)|\bR(?=(?:,| or| and) (?:Python|SQL)\b)|\bR programming\b"),

    "FastAPI": ("framework", r"\bfast ?api\b"),
    "Django": ("framework", r"\bdjango\b"),
    "Flask": ("framework", r"\bflask\b"),
    "Node.js": ("framework", r"\bnode\.?js\b|\bnest\.?js\b|\bexpress\.?js\b"),
    "Spring": ("framework", r"\bSpring ?Boot\b|\bSpring (?:framework|MVC)\b"),
    "React": ("frontend", r"\bReact(?:\.?js)?\b(?! to\b)|\breactjs\b"),
    "Angular": ("frontend", r"\bangular\b"),
    "Vue": ("frontend", r"\bvue(?:\.?js)?\b"),

    "SQL": ("sql", r"\bsql\b"),
    "PostgreSQL": ("database", r"\bpostgres(?:ql)?\b"),
    "MySQL": ("database", r"\bmysql\b|\bmariadb\b"),
    "SQL Server": ("database", r"\b(?:ms ?|microsoft )?sql server\b|\bmssql\b"),
    "Oracle Database": ("database", r"\boracle (?:db|database|sql)\b|\bpl/sql\b"),
    "MongoDB": ("nosql", r"\bmongo(?:db)?\b"),
    "Redis": ("nosql", r"\bredis\b"),
    "Elasticsearch": ("nosql", r"\belastic ?search\b"),

    "REST APIs": ("api", r"\bREST(?:ful)?\b|\bRestful\b|\bAPI (?:design|development|integrations?)\b"),
    "GraphQL": ("api", r"\bgraphql\b"),
    "gRPC": ("api", r"\bgrpc\b"),
    "Microservices": ("architecture", r"\bmicro ?-?services?\b"),
    "Kafka": ("queue", r"\bkafka\b"),
    "RabbitMQ": ("queue", r"\brabbit ?mq\b"),
    "Celery": ("queue", r"\bcelery\b"),

    "AWS": ("cloud", r"\baws\b|\bamazon web services\b"),
    "Azure": ("cloud", r"\bazure\b"),
    "Google Cloud": ("cloud", r"\bgcp\b|\bgoogle cloud\b"),
    "Docker": ("container", r"\bdocker\b"),
    "Kubernetes": ("orchestration", r"\bkubernetes\b|\bk8s\b"),
    "Terraform": ("infrastructure", r"\bterraform\b"),
    "CI/CD": ("delivery", r"\bci ?/ ?cd\b|\bcontinuous (?:integration|delivery|deployment)\b|\bgithub actions\b|\bjenkins\b"),
    "Linux": ("system", r"\blinux\b"),
    "Git": ("versioning", r"\bgit\b|\bgithub\b(?! actions)|\bgitlab\b"),
    "Automated testing": ("testing", r"\bunit tests?\b|\bunit testing\b|\bautomated test(?:s|ing)\b|\bpytest\b|\btest.driven\b"),

    "Machine learning": ("ml", r"\bmachine learning\b|\bML\b"),
    "Deep learning": ("ml", r"\bdeep learning\b|\bneural networks?\b"),
    "Large language models": ("genai", r"\bllms?\b|\blarge language models?\b|\bgenerative ai\b|\bgen ?ai\b"),
    "RAG": ("genai", r"\bRAG\b|\bretrieval.augmented\b"),
    "Prompt engineering": ("genai", r"\bprompt (?:engineering|design)\b"),
    "Computer vision": ("ml", r"\bcomputer vision\b"),
    "NLP": ("ml", r"\bnlp\b|\bnatural language processing\b"),
    "PyTorch": ("mltool", r"\bpytorch\b"),
    "TensorFlow": ("mltool", r"\btensorflow\b"),
    "scikit-learn": ("mltool", r"\bscikit.learn\b|\bsklearn\b"),
    "MLOps": ("mlops", r"\bmlops\b|\bmlflow\b"),

    "pandas": ("datatool", r"\bpandas\b"),
    "Spark": ("datatool", r"\b(?:apache |Py)?Spark\b"),
    "Airflow": ("pipeline", r"\bairflow\b"),
    "dbt": ("pipeline", r"\bdbt\b"),
    "ETL": ("etl", r"\betl\b|\belt\b|\bdata pipelines?\b"),
    "Data warehousing": ("warehouse", r"\bdata warehous(?:e|es|ing)\b|\bsnowflake\b|\bbigquery\b|\bredshift\b"),
    "Excel": ("spreadsheet", r"\bExcel\b(?! (?:in|at) (?:a|an|the|this|your|our)\b)|\b(?:ms|microsoft) excel\b"),
    "Power BI": ("bi", r"\bpower ?bi\b"),
    "Tableau": ("bi", r"\btableau\b"),
    "Looker": ("bi", r"\blooker\b"),
    "Statistics": ("statistics", r"\bstatistics\b|\bstatistical (?:analysis|methods?|model+ing)\b"),
    "Data visualisation": ("visualisation", r"\bdata visuali[sz]ations?\b|\bdashboards?\b"),

    "Agile": ("method", r"\bagile\b"),
    "Scrum": ("method", r"\bscrum\b"),
    "Waterfall": ("method", r"\bwaterfall\b"),
    "Jira": ("pmtool", r"\bjira\b"),
    "Microsoft Project": ("pmtool", r"\b(?:ms|microsoft) project\b"),
    "Asana": ("pmtool", r"\basana\b"),
    "Trello": ("pmtool", r"\btrello\b"),
    "Stakeholder management": ("stakeholders", r"\bstakeholders? (?:management|engagement|communications?)\b|\bmanag(?:e|ing) stakeholders?\b"),
    "Risk management": ("risk", r"\brisk (?:management|registers?|assessments?)\b"),
    "Budgeting": ("budget", r"\bbudget(?:s|ing)?\b"),
    "Change management": ("change", r"\bchange management\b"),
    "Requirements gathering": ("requirements", r"\brequirements? (?:gathering|elicitation|analysis)\b|\b(?:gather|elicit)(?:ing)? (?:business |user |functional )*requirements\b"),
    "Process mapping": ("process", r"\bprocess (?:mapping|model+ing)\b|\bbpmn\b"),
    "User stories": ("stories", r"\buser stories\b"),
    "User acceptance testing": ("uat", r"\buat\b|\buser acceptance test(?:s|ing)\b"),
    "PMP": ("pmcert", r"\bpmp\b"),
    "CAPM": ("pmcert", r"\bcapm\b"),
    "PRINCE2": ("pmcert", r"\bprince ?2\b"),
    "Scrum Master certificate": ("scrumcert", r"\bcsm\b|\bpsm\b|\bcertified scrum ?master\b"),
    "CBAP": ("bacert", r"\bcbap\b|\bccba\b|\becba\b"),
}
EXACT_CASE = {"Go", "R", "Rust", "Scala", "Spring", "React", "REST APIs", "RAG", "Spark", "Excel"}

KINDS = {name: kind for name, (kind, _) in SKILLS.items()}
PATTERNS = {name: re.compile(pattern, 0 if name in EXACT_CASE else re.I)
            for name, (_, pattern) in SKILLS.items()}

# Having the first really does mean having the second.
IMPLIES = {
    "PostgreSQL": ["SQL"], "MySQL": ["SQL"], "SQL Server": ["SQL"], "Oracle Database": ["SQL"],
    "FastAPI": ["Python", "REST APIs"], "Django": ["Python"], "Flask": ["Python"], "pandas": ["Python"],
    "Kubernetes": ["Docker"], "TypeScript": ["JavaScript"], "Scrum": ["Agile"],
    "RAG": ["Large language models"], "Deep learning": ["Machine learning"],
    "Power BI": ["Data visualisation"], "Tableau": ["Data visualisation"],
}


def skills_in(line):
    """Skills named in one line, in the order they appear."""
    found = {}
    for name, pattern in PATTERNS.items():
        match = pattern.search(line)
        if match:
            found[name] = match.start()
    # "SQL Server" names a database. It is not a separate request for SQL.
    if "SQL Server" in found and "SQL" in found and not re.search(r"\bsql\b(?! server)", line, re.I):
        del found["SQL"]
    return sorted(found, key=found.get)
