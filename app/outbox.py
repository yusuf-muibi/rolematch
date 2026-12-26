"""Puts an approved application together as an email and sends it from the user's Gmail."""
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formataddr, formatdate

from . import applications, gmail
from .attachments import cv_for, letter_file
from .cv import CVError, load_cv


def my_name():
    try:
        return load_cv().name
    except CVError:
        return ""


def compose(to, subject, text, copy="", files=(), answers_to=""):
    message = EmailMessage(policy=SMTP)
    message["From"] = formataddr((my_name(), gmail.address()))
    message["To"] = to
    if copy:
        message["Cc"] = copy
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    if answers_to:
        message["In-Reply-To"] = message["References"] = answers_to
    message.set_content(text)
    for name, content, kind in files:
        main, sub = kind.split("/")
        message.add_attachment(content, maintype=main, subtype=sub, filename=name)
    return message


def files_for(application, with_letter):
    cv = cv_for(application.job.role)
    files = [(cv.name, cv.read_bytes(), "application/pdf")] if cv else []
    if with_letter and application.cover_letter:
        files.append((f"Cover letter {my_name()}".strip() + ".docx", letter_file(application.cover_letter),
                      "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))
    return files


def send(db, application, version, with_letter=False):
    """Send it once. When it is not certain that it went, it stays marked, and the user looks in Gmail."""
    if not cv_for(application.job.role):
        raise applications.ApplicationError("Add your CV on the Profile page first, so it can be attached.")
    message = compose(application.send_to, application.subject, application.email, application.copy_to,
                      files_for(application, with_letter))
    applications.begin_sending(db, application, version)
    try:
        thread, reference = gmail.send(message)
    except gmail.Unsure as error:
        raise applications.ApplicationError(
            f"{error}. Look in your Gmail under Sent. If it is there, choose I sent it. If not, wait a few minutes and send it again.") from None
    except gmail.GmailError as error:
        applications.not_sent(db, application, application.version)
        raise applications.ApplicationError(f"Not sent. {error}.") from None
    applications.sent(db, application, application.version, thread, reference)



def follow_up(db, application, version, text):
    """Send a reminder in the same conversation, once."""
    text = applications.clean_text(text)
    last = application.replies[-1] if application.replies else None
    thread = application.gmail_thread
    subject = f"Re: {application.subject}" if thread else f"Following up: {application.subject}"
    message = compose(application.send_to, subject, text, application.copy_to,
                      answers_to=(last.gmail_reference if last and last.gmail_thread == thread else "") or application.gmail_reference)
    applications.begin_sending(db, application, version, applications.WAITING)
    try:
        gmail.send(message, thread)
    except gmail.Unsure as error:
        raise applications.ApplicationError(
            f"{error}. Look in your Gmail under Sent. If it is there, choose I followed up today.") from None
    except gmail.GmailError as error:
        applications.not_sent(db, application, application.version)
        raise applications.ApplicationError(f"Not sent. {error}.") from None
    applications.followed_up(db, application, application.version, "From your Gmail")
