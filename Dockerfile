# For a server. On your own computer, python start.py is simpler.
FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt ./
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY alembic.ini profile.example.toml cv.example.toml answers.example.toml ./
COPY migrations ./migrations
COPY app ./app
# Hosts mount volumes as root, so this stays root to be able to write there.
CMD ["python", "-m", "app.serve"]
