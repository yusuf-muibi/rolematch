"""Which of the wanted roles a job title belongs to. Titles only, on purpose:
descriptions mention every tool under the sun and would match almost anything."""
import re

ROLES = {
    # First, so "Data Scientist, NLP" is data science. A title that also names an AI engineer stays with AI.
    "data_scientist": r"""^(?!.*\b(ai|ml|llm|nlp|machine\ learning|deep\ learning|mlops)\ (engineer|developer|architect)\b)
        .*\bdata\ (scientist|science\ (engineer|specialist|developer))\b""",
    "ai_engineer": r"""\b(ai|a\.i\.|ml|llm|nlp|machine\ learning|deep\ learning|generative\ ai|genai
        |artificial\ intelligence|mlops|computer\ vision)\b.*\b(engineer|developer|scientist|specialist|architect)
        |\b(engineer|developer|scientist|architect)\b.*\b(ai|ml|llm|nlp|machine\ learning)\b
        |\bmlops\b""",
    "data_analyst": r"""\bdata\ (analytics|engineer|specialist)\b|\bdata\b[^,]*\banalyst\b
        |\b(bi|business\ intelligence|power\ ?bi|reporting|insights?|analytics)\ (analyst|developer|engineer|specialist)\b""",
    "business_analyst": r"\b(business|systems?|process|product)\b[^,]*\banalyst\b",
    "project_manager": r"""\b(project|programme|program|delivery)\ (manager|coordinator|co ordinator|lead|officer)\b
        |\bscrum\ master\b|\bagile\ (coach|lead)\b|\bpmo\b""",
    "backend_engineer": r"""\bback\ ?end\b
        |\b(software|python|django|flask|fastapi|api|platform|full\ ?stack|node|node\ js)\ (engineer|developer|programmer)\b
        |\bsoftware\ (engineering|development)\b
        |\b(engineer|developer)\b.*\b(back\ ?end|python|full\ ?stack)\b|\bprogrammer\b
        |\b(full\ ?stack|(python|django|flask|fastapi|node)\b.*\bweb)\b.*\b(engineer|developer)\b""",
    # Last, so a title that names both ends stays with the back end, as full stack work does.
    "frontend_engineer": r"""\bfront\ ?end\b.*\b(engineer|developer|programmer|architect|(tech|technical|team)\ lead)\b
        |\b(engineer|developer|programmer|architect)\b.*\bfront\ ?end\b
        |\bweb\ ((and|&)\ )?mobile\b.*\b(engineer|developer)\b
        |\b(web|website|web\ ?app(lication)?s?|ui|ux|react|react\ ?js|next\ ?js|vue|vue\ ?js|angular|angular\ ?js|svelte
        |javascript|typescript|js|wordpress|webflow|shopify)\ (engineer|developer|programmer|architect)\b""",
}
ROLES = {name: re.compile(p, re.X) for name, p in ROLES.items()}

# Real job titles that share a word with a wanted role but are different work.
NOT_WANTED = re.compile(
    r"\b(construction|civil|site|firmware|mobile|building|quantity|architectural|solar|electrical|mechanical"
    r"|android|ios|sales|account)\b"
    r"|^(?!.*\b(full ?stack|back ?end)\b).*\bfront ?end\b"
)
# "Front end" is also an early stage of oil and gas projects (FEED), and a part of a radio or a chip.
NOT_FRONT_END = re.compile(
    r"\b(construction|civil|firmware|solar|electrical|mechanical|structural|piping|process engineer|feed"
    r"|engineering design|analog|rf|asic|fpga|sales)\b"
    r"|^(?!.*\bweb\b).*\b(mobile|android|ios|react native|flutter)\b"
)
TEACHING = re.compile(r"\b(professor|lecturer|teacher|tutor|instructor|trainer)\b")
NOT_WANTED_FOR = {"project_manager": NOT_WANTED, "backend_engineer": NOT_WANTED,
                  "ai_engineer": NOT_WANTED, "data_scientist": NOT_WANTED, "frontend_engineer": NOT_FRONT_END,
                  "business_analyst": re.compile(r"\b(sales|business development)\b")}


def role_for(title):
    text = re.sub(r"[/\-–—_.()|]+", " ", str(title or "").lower())
    text = re.sub(r"\s+", " ", text)
    if TEACHING.search(text):
        return None
    for name, pattern in ROLES.items():
        if pattern.search(text):
            blocked = NOT_WANTED_FOR.get(name)
            if blocked and blocked.search(text):
                continue
            return name
    return None


def years_from(text):
    """'7 - 10 years' gives (7, 10). '2 - years' gives (2, None)."""
    numbers = [int(n) for n in re.findall(r"\d+", str(text or "")) if int(n) <= 50]
    if not numbers:
        return None, None
    low = numbers[0]
    high = numbers[1] if len(numbers) > 1 and numbers[1] >= low else None
    return low, high
