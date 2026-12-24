import json
from pathlib import Path

import pytest

from modernizer.catalog import Catalog


def solution(folder: Path, file: str = "Shop.sln") -> Path:
    (folder / file).parent.mkdir(parents=True)
    (folder / file).write_text("")
    return folder


@pytest.fixture
def root(tmp_path) -> Path:
    folder = tmp_path / "code"
    folder.mkdir()
    return folder


@pytest.fixture
def open_catalog(tmp_path, root):
    """Each call is a new start of the server with the same saved list."""
    return lambda *named: Catalog(list(named), root, tmp_path / "home/web/projects.json")


@pytest.mark.parametrize("form", ["{}", '"{}"', "  {}  ", "{}/", "{}/../My Mașini"])
def test_a_path_can_be_written_in_several_ways(root, open_catalog, form):
    folder = solution(root / "My Mașini")
    offer = open_catalog().load(form.format(folder))
    assert (offer.name, offer.root, offer.kind) == ("My Mașini", folder.resolve(), "upgrade")


@pytest.mark.parametrize("file", ["A.slnx", "A.csproj", "src/app/A.vbproj"])
def test_solutions_and_projects_in_subfolders_are_found(root, open_catalog, file):
    assert open_catalog().load(str(solution(root / "app", file))).name == "app"


def test_a_folder_without_a_project_is_refused(root, open_catalog):
    (root / "empty").mkdir()
    solution(root / "built", "bin/A.csproj")
    (root / "file.txt").write_text("")
    catalog = open_catalog()
    for name, reason in (("empty", "no solution"), ("built", "no solution"), ("file.txt", "not a folder")):
        with pytest.raises(ValueError, match=reason):
            catalog.load(str(root / name))
    assert catalog.offers == []


def test_a_link_does_not_lead_out_of_the_root(tmp_path, root, open_catalog):
    outside = solution(tmp_path / "secret")
    try:
        (root / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Windows allows links only in developer mode")
    catalog = open_catalog()
    with pytest.raises(ValueError, match="outside"):
        catalog.load(str(root / "link"))
    assert catalog.browse()["folders"] == []


def test_the_home_folder_is_not_a_project(root, open_catalog, monkeypatch):
    home = solution(root / "me", "code/shop/Shop.sln")
    monkeypatch.setattr(Path, "home", lambda: home)
    for folder in (home, root):
        with pytest.raises(ValueError, match="more than one project"):
            open_catalog().load(str(folder))


def test_loaded_projects_survive_a_restart(root, open_catalog):
    first, second = solution(root / "a/shop"), solution(root / "b/shop")
    catalog = open_catalog(first)
    assert catalog.load(str(second)).name == "shop (2)", "equal names stay apart"
    assert catalog.load(str(second)).name == "shop (2)", "loading twice changes nothing"
    assert catalog.load(str(first)).name == "shop"
    restarted = open_catalog(first)
    assert [offer.name for offer in restarted.offers] == ["shop", "shop (2)"]
    restarted.remove("shop (2)")
    restarted.remove("shop")
    assert restarted.offers == []
    assert [offer.name for offer in open_catalog(first).offers] == ["shop"], "named again, so it is back"
    assert open_catalog().offers == []


def test_a_missing_folder_is_skipped_but_not_forgotten(root, open_catalog):
    shop = solution(root / "shop")
    open_catalog().load(str(shop))
    shop.rename(root / "moved")
    catalog = open_catalog()
    assert catalog.offers == [] and "not a folder" in catalog.skipped[0]
    catalog.load(str(solution(root / "other")))
    (root / "moved").rename(shop)
    assert {offer.name for offer in open_catalog().offers} == {"shop", "other"}


def test_an_invalid_configuration_is_explained(root, open_catalog):
    folder = solution(root / "orders", "modernizer.json")
    with pytest.raises(ValueError, match="is not valid"):
        open_catalog().load(str(folder))
    (folder / "modernizer.json").write_text(json.dumps({"name": "Orders", "root_namespace": "Orders"}))
    offer = open_catalog().load(str(folder))
    assert (offer.name, offer.kind) == ("Orders", "migration")


def test_browsing_hides_what_is_not_a_project(root, open_catalog):
    solution(root / "Shop")
    for name in ("alpha", ".git", "node_modules", "$Recycle.Bin"):
        (root / name).mkdir()
    top = open_catalog().browse()
    assert [(folder["name"], folder["is_project"]) for folder in top["folders"]] == [("alpha", False), ("Shop", True)]
    assert (top["path"], top["parent"], top["is_project"]) == (str(root), None, False)
    assert open_catalog().browse(str(root / "Shop"))["parent"] == str(root)
