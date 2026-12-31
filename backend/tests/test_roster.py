# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Roster revival tests — 19 bots, charters applied Dec 11, 2026.

Pins the roster-apply plan: stable ids, teams in `owner`, Title Judge
and Fuel Log parked hidden, no grok label anywhere in the seed, reseed
upserts without deleting, pocketpal/Qwen defaults.
"""
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db import SEED_BOTS, Base, Bot, reseed_bots, seed_bots

QWEN = "Qwen2.5-3B-Instruct-Q4_K_M"

EXPECTED_IDS = {
    # kept six
    "time-auditor", "github-viewer", "developer", "researcher",
    "security-auditor", "llamaxia-judge",
    # revived named
    "calorie-tracker", "technical-explainer", "david-todoist",
    "youtube-titles", "new-discord-manager", "inbox",
    # revived hidden slots
    "hidden-bot-1", "hidden-bot-2", "hidden-bot-3", "hidden-bot-4",
    "hidden-bot-5", "hidden-bot-6", "hidden-bot-7",
}

EXPECTED_TEAMS = {
    "crocbot-roster": 13,
    "pilots-desk": 3,
    "open-loop-crew": 1,
    "creator-track": 1,
    "home-crew": 1,
}


def _by_id():
    return {b["id"]: b for b in SEED_BOTS}


def _fresh_db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def test_seed_has_19_entries_with_stable_ids():
    assert len(SEED_BOTS) == 19
    assert set(_by_id()) == EXPECTED_IDS


def test_no_grok_label_anywhere_in_seed():
    for bot in SEED_BOTS:
        assert not bot["model"].startswith("grok"), bot["id"]
        assert bot["model"] in (QWEN, "rule-based"), bot["id"]
    rule_based = {b["id"] for b in SEED_BOTS if b["model"] == "rule-based"}
    assert rule_based == {"security-auditor", "hidden-bot-1", "hidden-bot-5"}


def test_teams_via_owner_match_the_map():
    counts = {}
    for bot in SEED_BOTS:
        counts[bot["owner"]] = counts.get(bot["owner"], 0) + 1
    assert counts == EXPECTED_TEAMS


def test_parked_bots_hidden_rest_visible():
    hidden = {b["id"] for b in SEED_BOTS if b.get("hidden")}
    assert hidden == {"youtube-titles", "calorie-tracker"}
    assert _by_id()["youtube-titles"]["name"] == "Title Judge"
    assert _by_id()["calorie-tracker"]["name"] == "Fuel Log"


def test_revived_names_and_prompts():
    names = {b["id"]: b["name"] for b in SEED_BOTS}
    assert names["technical-explainer"] == "Plain Talk"
    assert names["david-todoist"] == "Tap List"
    assert names["new-discord-manager"] == "Crew Room Keeper"
    assert names["hidden-bot-7"] == "Proof Runner"
    for bot in SEED_BOTS:
        assert bot["system_prompt"].strip(), bot["id"]
        assert bot["tools"], bot["id"]


def test_reseed_upserts_stale_row_without_deleting():
    db = _fresh_db()
    # Stale pre-revival row + a bot no longer in the seed.
    db.add(Bot(id="david-todoist", name="David Todoist", model="grok-4.3",
               description="old", owner="", hidden=False))
    db.add(Bot(id="retired-bot", name="Retired", model="grok-4.3"))
    db.commit()

    inserted, updated = reseed_bots(db)
    assert inserted == 18
    assert updated == 1

    tap_list = db.get(Bot, "david-todoist")
    assert tap_list.name == "Tap List"
    assert tap_list.model == QWEN
    assert tap_list.owner == "pilots-desk"
    # Never deletes: the retired bot survives reseed.
    assert db.get(Bot, "retired-bot") is not None
    assert db.query(Bot).count() == 20

    # Idempotent: second run inserts nothing.
    inserted, updated = reseed_bots(db)
    assert inserted == 0
    assert updated == 19
    db.close()


def test_seed_bots_fresh_install():
    db = _fresh_db()
    assert seed_bots(db) == 19
    assert seed_bots(db) == 0
    db.close()


def test_engine_and_model_defaults(monkeypatch):
    monkeypatch.delenv("CROCBOT_ENGINE", raising=False)
    monkeypatch.delenv("POCKETPAL_MODEL", raising=False)
    settings = Settings()
    assert settings.default_engine == "stub"  # ZD-238
    assert settings.pocketpal_model == QWEN
