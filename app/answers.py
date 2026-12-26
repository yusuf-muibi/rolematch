"""The answers that application forms ask for again and again, kept ready to paste. Optional."""
import os
import tomllib
from pathlib import Path

from .profile import is_example, where_in

DEFAULT_PATH = "private/answers.toml"
MOST, LONGEST = 60, 3000


class AnswersError(Exception):
    """The answers cannot be read. The message never repeats them."""


def answers_path():
    return Path(os.environ.get("ROLEMATCH_ANSWERS") or DEFAULT_PATH)


def load_answers(path=None):
    """[(question, answer)] in the order they were written. Nobody has to keep any."""
    path = Path(path or answers_path())
    try:
        return read_answers(path.read_text(encoding="utf-8-sig"), path)
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError):
        raise AnswersError("The answers could not be read") from None


def read_answers(text, path=None):
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise AnswersError(f"The answers are not written in the right form: {where_in(error)}") from None
    if is_example(path, data, "answers.example.toml"):
        raise AnswersError("The answers are still those of the invented example person")
    if not all(isinstance(value, str) for value in data.values()):
        raise AnswersError('Write each one as "Question" = "Answer", with quotes around both')
    if len(data) > MOST or any(len(q) > 300 or len(a) > LONGEST for q, a in data.items()):
        raise AnswersError(f"Keep it to {MOST} answers of at most {LONGEST:,} characters")
    return [(question.strip(), answer.strip()) for question, answer in data.items() if answer.strip()]
