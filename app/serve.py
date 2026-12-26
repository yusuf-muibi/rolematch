"""Runs rolematch on a server, such as Railway: python -m app.serve

It prepares the database, serves the pages and keeps reading the job sites, all from one container.
Everything that must last is kept in one folder, so that folder has to be a volume."""
import os
import signal
import subprocess
import sys
from pathlib import Path

SHORTEST_KEY = 20


def settings(env):
    """What has to be added to the environment. Refuses a setup that would leak or lose things."""
    if len(env.get("ROLEMATCH_API_KEY", "")) < SHORTEST_KEY:
        sys.exit(f"Set ROLEMATCH_API_KEY to a long random value, at least {SHORTEST_KEY} characters. "
                 "It is the only thing between the internet and your applications.")
    volume = env.get("RAILWAY_VOLUME_MOUNT_PATH") or ("/data" if os.path.ismount("/data") else "")
    if env.get("RAILWAY_ENVIRONMENT_NAME") and not volume:
        sys.exit("Attach a volume to this service, with /data as its mount path. "
                 "Without one, your profile and applications would be lost at the next update.")
    data = Path(volume or env.get("ROLEMATCH_DATA") or "/data")
    wanted = {"DATABASE_URL": f"sqlite:///{data / 'rolematch.db'}", "ROLEMATCH_PROFILE": str(data / "profile.toml"),
              "ROLEMATCH_CV": str(data / "cv.toml"), "ROLEMATCH_ANSWERS": str(data / "answers.toml"),
              "ROLEMATCH_GMAIL": str(data / "gmail.json"), "ROLEMATCH_GEMINI": str(data / "gemini.json"), "ROLEMATCH_CVS": str(data / "cvs"),
              "ROLEMATCH_SIGN_IN": str(data / "sign_in.json")}
    return {name: value for name, value in wanted.items() if not env.get(name)}


def main():
    added = settings(os.environ)
    os.environ.update(added)
    if "DATABASE_URL" in added:
        Path(os.environ["ROLEMATCH_PROFILE"]).parent.mkdir(parents=True, exist_ok=True)
    if subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"]).returncode:
        sys.exit("The database could not be prepared. The reason is shown above.")

    import uvicorn  # after the settings, because the app reads them
    # Hosts stop a program with this signal. Leaving in the normal way lets the reader be stopped too.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    reader = subprocess.Popen([sys.executable, "-m", "app.collect", "--keep"])
    try:
        print("rolematch is running.", flush=True)
        uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.environ.get("PORT") or 8000), log_level="warning")
    finally:
        reader.terminate()
        reader.wait()


if __name__ == "__main__":
    main()
