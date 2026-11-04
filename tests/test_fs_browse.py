"""Folder picker: translatable suggestion keys and the 'New folder' action (owner 2026-11-04: the English dashboard showed Turkish shortcuts and there was no way to create a folder)."""
import os

import pytest

from server import fs_browse as FB


def test_suggestions_carry_a_key_the_dashboard_translates(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Desktop").mkdir()
    sug = FB.suggestions()
    assert {s["key"] for s in sug} >= {"home", "desktop"} and all(s["key"] and s["name"] and os.path.isdir(s["path"]) for s in sug)


def test_a_new_folder_is_created_inside_an_existing_folder(tmp_path):
    out = FB.make_folder(str(tmp_path), "my-app")
    assert out["name"] == "my-app" and os.path.isdir(out["path"]) and out["parent"] == str(tmp_path)
    assert FB.browse(str(tmp_path))["dirs"][0]["name"] == "my-app"
    assert FB.make_folder(str(tmp_path), "  padded  ")["name"] == "padded"           # surrounding spaces are trimmed, not kept


@pytest.mark.parametrize("bad", ["", "   ", ".", "..", "a/b", "a\\b", "..\\x", "con", "NUL", "aux.txt", "name.", 'a"b', "a:b", "a*b", "a?b", "a<b", "x" * 101, "tab\tname"])
def test_unsafe_or_invalid_names_are_refused(tmp_path, bad):
    with pytest.raises(FB.BrowseError) as e:
        FB.make_folder(str(tmp_path), bad)
    assert e.value.status_code == 400
    assert os.listdir(tmp_path) == []                                          # nothing was created


def test_existing_names_and_missing_parents_get_clear_errors_and_no_intermediate_folders(tmp_path):
    (tmp_path / "taken").mkdir()
    with pytest.raises(FB.BrowseError) as e:
        FB.make_folder(str(tmp_path), "taken")
    assert e.value.status_code == 409
    with pytest.raises(FB.BrowseError) as e2:
        FB.make_folder(str(tmp_path / "does-not-exist"), "x")
    assert e2.value.status_code == 404 and not (tmp_path / "does-not-exist").exists()                # parents are never created implicitly
    with pytest.raises(FB.BrowseError):
        FB.make_folder("", "x")
    with pytest.raises(FB.BrowseError):
        FB.make_folder(str(tmp_path / "taken" / "nested"), "x")


def test_the_endpoint_creates_the_folder_and_reports_errors(client, tmp_path):
    ok = client.post("/api/fs/mkdir", json={"parent": str(tmp_path), "name": "workspace-one"})
    assert ok.status_code == 200 and ok.json()["path"] == str(tmp_path / "workspace-one") and (tmp_path / "workspace-one").is_dir()
    assert client.post("/api/fs/mkdir", json={"parent": str(tmp_path), "name": "workspace-one"}).status_code == 409
    assert client.post("/api/fs/mkdir", json={"parent": str(tmp_path), "name": "../escape"}).status_code == 400
    assert not (tmp_path.parent / "escape").exists()
