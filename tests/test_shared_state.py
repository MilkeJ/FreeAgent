"""A diagnostic profile can share live conversations and sign-in without sharing its preferences."""
import os

import pytest

from freehand import cli, daemon, hooks, session, snapshots, usercommands, workbench
from freehand.runtime import auth, calltrace
from freehand.runtime.agent import Agent, SessionBusy


def test_private_profile_and_shared_session_store(tmp_path, monkeypatch, isolated_home):
    original = auth.home()
    assert auth.state_home() == original == isolated_home
    session.save_setting("theme", "dark")
    session.save_setting("hooks", {"pre_bash": ["exit 1"]})
    project = tmp_path / "project"
    project.mkdir()
    session.set_trust(project, True)
    d = session.create(project, interactive=True)
    store = snapshots.store_for(project)
    identity = auth.Store()
    lock = session.session_lock_path(d)
    profile = tmp_path / "diagnostic"
    monkeypatch.setenv("FREEHAND_HOME", str(profile))
    monkeypatch.setenv("FREEAGENT_SHARED_HOME", str(original))
    assert auth.home() == profile and auth.state_home() == original
    assert auth.Store().root == identity.root and auth.Store().path == identity.path
    assert auth.Store(profile).root == profile
    assert session.find(d.name) == d
    assert session.session_lock_path(d) == lock
    with Agent(d)._session_lock(), pytest.raises(SessionBusy):
        Agent(d).submit("cannot run concurrently")
    assert not hooks.configured("pre_bash") and session.trust(project) is None
    assert session.skill_dirs(project, project=False) == {profile / "skills": "freehand"}
    assert usercommands.command_dirs(project, project=False) == [profile / "commands"]
    assert session.settings_path() == profile / "config.json"
    assert daemon.state_path().parent == profile
    session.save_setting("theme", "light")
    assert snapshots.store_for(project) == store
    assert calltrace.trace_dir(d) == original / "trace" / d.name
    new = session.create(None, interactive=True)
    assert new.parent == original / "sessions"
    assert {row["id"] for row in workbench.all_records()} == {new.name, d.name}
    assert cli.main(["gc", "--dry-run"]) == 2
    session.trash(new)
    assert [row["id"] for row in workbench.all_records(trash=True)] == [new.name]
    monkeypatch.delenv("FREEAGENT_SHARED_HOME")
    assert session.find(d.name) is None and auth.Store().root == profile
    monkeypatch.setenv("FREEHAND_HOME", str(original))
    assert session.load_settings()["theme"] == "dark" and session.find(d.name) == d


def test_shared_home_fails_closed_on_a_missing_relative_or_public_location(tmp_path, monkeypatch):
    for root in (".", str(tmp_path / "missing")):
        monkeypatch.setenv("FREEAGENT_SHARED_HOME", root)
        with pytest.raises(ValueError):
            auth.Store()
    if hasattr(os, "getuid"):
        public = tmp_path / "public"
        public.mkdir()
        public.chmod(0o755)
        monkeypatch.setenv("FREEAGENT_SHARED_HOME", str(public))
        with pytest.raises(ValueError):
            session.sessions_dir()


def test_only_original_profile_schedules_snapshot_maintenance(tmp_path, monkeypatch, isolated_home):
    from freehand import snapshot_gc

    repo = auth.home() / "snapshots" / "example"
    repo.mkdir(parents=True)
    marker = repo.parent / ".last-maintenance"
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "diagnostic"))
    monkeypatch.setenv("FREEAGENT_SHARED_HOME", str(isolated_home))
    snapshot_gc.schedule(repo)
    assert not marker.exists()
    monkeypatch.delenv("FREEAGENT_SHARED_HOME")
    monkeypatch.setenv("FREEHAND_HOME", str(isolated_home))
    snapshot_gc.schedule(repo)
    assert marker.is_file()
