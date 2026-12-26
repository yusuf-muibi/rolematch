"""The setup for a server."""
import os
import signal
import socket
import subprocess
import sys
import time

import httpx
import pytest

import start
from app import serve

KEY = "a-long-random-value-for-tests"


def test_everything_that_must_last_is_on_the_volume():
    added = serve.settings({"ROLEMATCH_API_KEY": KEY, "RAILWAY_ENVIRONMENT_NAME": "production",
                            "RAILWAY_VOLUME_MOUNT_PATH": "/keep"})
    assert added == {"DATABASE_URL": "sqlite:////keep/rolematch.db", "ROLEMATCH_PROFILE": "/keep/profile.toml",
                     "ROLEMATCH_CV": "/keep/cv.toml", "ROLEMATCH_ANSWERS": "/keep/answers.toml",
                     "ROLEMATCH_GMAIL": "/keep/gmail.json", "ROLEMATCH_GEMINI": "/keep/gemini.json",
                     "ROLEMATCH_CVS": "/keep/cvs", "ROLEMATCH_SIGN_IN": "/keep/sign_in.json"}
    assert serve.settings({"ROLEMATCH_API_KEY": KEY})["DATABASE_URL"] == "sqlite:////data/rolematch.db"


def test_what_the_owner_set_is_kept():
    mine = {"ROLEMATCH_API_KEY": KEY, "DATABASE_URL": "postgresql://a", "ROLEMATCH_PROFILE": "/x/p.toml"}
    assert set(serve.settings(mine)) == {"ROLEMATCH_CV", "ROLEMATCH_ANSWERS", "ROLEMATCH_GMAIL", "ROLEMATCH_GEMINI", "ROLEMATCH_CVS", "ROLEMATCH_SIGN_IN"}


@pytest.mark.parametrize("key", ["", "short"])
def test_a_weak_key_is_refused_on_the_internet(key):
    with pytest.raises(SystemExit, match="at least 20 characters"):
        serve.settings({"ROLEMATCH_API_KEY": key})


def test_a_server_that_would_forget_everything_does_not_start():
    with pytest.raises(SystemExit, match="Attach a volume"):
        serve.settings({"ROLEMATCH_API_KEY": KEY, "RAILWAY_ENVIRONMENT_NAME": "production"})


@pytest.mark.skipif(os.name == "nt", reason="servers run Linux")
def test_it_serves_stops_cleanly_and_remembers(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {**{k: v for k, v in os.environ.items() if not k.startswith(("ROLEMATCH_", "RAILWAY_", "DATABASE_URL"))},
           "ROLEMATCH_API_KEY": KEY, "ROLEMATCH_DATA": str(tmp_path / "data"), "PORT": str(port),
           "HTTPS_PROXY": "http://127.0.0.1:9", "NO_PROXY": ""}  # a test must never visit the job sites

    def run():
        server = subprocess.Popen([sys.executable, "-m", "app.serve"], env=env, start_new_session=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            for _ in range(120):
                if start.answers(port):
                    break
                assert server.poll() is None, server.stdout.read()
                time.sleep(0.25)
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as browser:
                browser.post("/login", data={"key": KEY})
                before = browser.get("/profile").text
                saved = browser.post("/profile/facts", data={"text": 'name = "Bola Test"\n[[projects]]\nname = "Shelf"\n'
                                                                     '[[projects.facts]]\ndid = "Built it in Python"\n'})
            assert saved.status_code == 303
            server.send_signal(signal.SIGTERM)
            assert server.wait(30) == 0
            with pytest.raises(ProcessLookupError):
                os.killpg(server.pid, 0)  # the reader went with it
        finally:
            if server.poll() is None:
                os.killpg(server.pid, signal.SIGKILL)
        return before
    assert "Ada Example" in run()
    assert "Bola Test" in run()
