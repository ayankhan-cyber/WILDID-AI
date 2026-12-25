import pytest

from src import profile_db as db
from src import species_library as lib


@pytest.fixture
def dbp(tmp_path):
    p = tmp_path / "t.db"
    db.init_db(p)
    return p


def count(p):
    return len(db.list_species(path=p))


def test_name_variants_resolve_to_one_entry(dbp):
    n = count(dbp)
    for common, sci in [("Tiger", None), ("Bengal tiger", "Panthera tigris"), ("tiger", None), (None, "Panthera tigris tigris"),
                        ("Royal Bengal Tiger", None), ("TIGER", "panthera tigris (Linnaeus, 1758)")]:
        assert lib.resolve(common, sci, path=dbp)["common_name"] == "Tiger"
    assert count(dbp) == n


def test_spelling_and_punctuation_variants(dbp):
    n = count(dbp)
    for name in ("Wild boar", "wild-boar", "Wild  Boar", "wild_boar", "WILD BOAR", "wild pig", "Sus scrofa"):
        assert lib.resolve(name, path=dbp)["common_name"] == "Wild boar", name
    assert count(dbp) == n


def test_new_species_created_once_with_its_aliases(dbp):
    a = lib.resolve("African bush elephant", "Loxodonta africana", category="Mammal", path=dbp)
    b = lib.resolve("African elephant", "Loxodonta africana", path=dbp)            # same scientific name, other common name
    assert a["species_id"] == b["species_id"] and a["common_name"] == "African bush elephant"
    assert lib.resolve("african-bush-elephant", path=dbp)["species_id"] == a["species_id"]
    assert lib.resolve("Elephant", path=dbp)["common_name"] == "Elephant"          # the Asian elephant entry is a different species


def test_scientific_name_beats_conflicting_common_name(dbp):
    row = lib.resolve("Big cat", "Panthera pardus", path=dbp)
    assert row["common_name"] == "Leopard"


def test_unknown_not_created_without_names_and_create_false(dbp):
    assert lib.resolve(None, None, path=dbp) is None
    assert lib.resolve("Quokka", create=False, path=dbp) is None
    assert lib.resolve("Quokka", "Setonix brachyurus", path=dbp)["scientific_name"] == "Setonix brachyurus"


def test_species_rank_name():
    assert lib.species_rank_name("Panthera tigris tigris (Linnaeus, 1758)") == "panthera tigris"
    assert lib.species_rank_name("Cervidae") == "" and lib.species_rank_name(None) == ""


def test_folder_names_are_safe(dbp):
    row = lib.resolve("Père David's deer / elk", "Elaphurus davidianus", path=dbp)
    assert lib.folder_name(row) == "Pre_Davids_deer__elk".replace("__", "__") or "/" not in lib.folder_name(row)
    assert "/" not in lib.folder_name(row) and "'" not in lib.folder_name(row)


def test_enrich_fills_facts_and_records_sources(dbp, tmp_path):
    row = lib.resolve("Chital", "Axis axis", path=dbp)
    gbif = lambda sci: {"class": "Mammalia", "order": "Artiodactyla", "family": "Cervidae", "genus": "Axis", "taxon_key": 1, "iucn": "Least Concern"}
    wiki = lambda t: ("The chital is a deer.", "Open forests of South Asia.", None, "Chital")
    out = lib.enrich(row["species_id"], path=dbp, fetch_gbif=gbif, fetch_wiki=wiki)
    assert (out["family"], out["iucn_status"], out["category"]) == ("Cervidae", "Least Concern", "Mammal")
    assert "GBIF" in out["info_source"] and "Wikipedia" in out["info_source"] and out["habitat"].startswith("Open forests")
    again = lib.enrich(row["species_id"], path=dbp, fetch_gbif=lambda s: 1 / 0, fetch_wiki=lambda t: 1 / 0)
    assert again["enriched_at"] == out["enriched_at"]                              # no second fetch


def test_enrich_never_overwrites_operator_edits_or_invents(dbp):
    tiger = lib.get(name="Tiger", path=dbp)
    gbif = lambda sci: {"class": "Mammalia", "order": "Carnivora", "family": "Felidae", "genus": "Panthera", "taxon_key": 5, "iucn": "Least Concern"}
    out = lib.enrich(tiger["species_id"], path=dbp, fetch_gbif=gbif, fetch_wiki=lambda t: None, force=True)
    assert out["iucn_status"] == "Endangered"                                       # existing value kept
    def boom(sci): raise OSError("offline")
    row = lib.resolve("Quokka", "Setonix brachyurus", path=dbp)
    out = lib.enrich(row["species_id"], path=dbp, fetch_gbif=boom, fetch_wiki=boom)
    assert out["enriched_at"] is None and out["family"] is None                     # offline: left blank, not guessed


@pytest.mark.parametrize("gbif_class,expected", [("Squamata", "Reptile"), ("Crocodylia", "Reptile"), ("Teleostei", "Fish"),
                                                 ("Elasmobranchii", "Fish"), ("Aves", "Bird"), ("Insecta", "Insect")])
def test_gbif_class_names_map_to_categories(dbp, gbif_class, expected):
    row = lib.resolve(f"Test {gbif_class}", f"Testus {gbif_class.lower()}", path=dbp)
    out = lib.enrich(row["species_id"], path=dbp, fetch_wiki=lambda t: None,
                     fetch_gbif=lambda s: {"class": gbif_class, "order": None, "family": "F", "genus": "Testus", "taxon_key": 1, "iucn": None})
    assert out["category"] == expected
