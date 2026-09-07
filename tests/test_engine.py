"""エンジンの進行テスト。

LLM をスタブに差し替えて、同票 → 決選投票、独裁者のリダイレクト、
狩人の発動といった、実対局では滅多に起きない経路を確実に通す。

旧実装ではこの層をテストする方法が無かった（``main()`` に print と
``input()`` と LLM 呼び出しが混ざっていた）。
"""

from __future__ import annotations

import re

import pytest

from zinro import events as ev
from zinro.config import Settings
from zinro.engine import ALL_PLAYERS, Engine
from zinro.llm import Usage
from zinro.roles import Camp, Role
from zinro.state import SKIP
from zinro.strategy import StrategyIndex
from tests.conftest import ROOT

PLAYER_IN_SYSTEM = re.compile(r"プレイヤー「([A-D]|USER)」")

UTTERANCE = "私は村人です。皆さんの発言を踏まえて、最も疑わしい相手に投票します。"


class ScriptedClient:
    """``OllamaClient`` の差し替え。決定を台本から返す。"""

    def __init__(self, votes=None, cos=None, targets=None):
        self.votes = votes or {}
        self.cos = cos or {}
        self.targets = targets or {}
        self.usage = Usage()
        self.calls: list[str] = []

    # ---- OllamaClient と同じ形 ----
    def preflight(self):
        return None

    def available_models(self):
        return ["scripted"]

    def map_parallel(self, tasks, max_workers=None):
        return [task() for task in tasks]

    def chat(self, system, user, **kwargs):
        from zinro.llm import LLMResult

        return LLMResult(text=UTTERANCE, elapsed=0.0)

    def chat_stream(self, system, user, **kwargs):
        yield UTTERANCE

    def chat_json(self, system, user, schema, **kwargs):
        player = self._player(system)
        properties = schema["properties"]
        self.calls.append(f"{player}:{','.join(sorted(properties))}")

        if "target" in properties:
            options = properties["target"]["enum"]
            return {
                "target": self.targets.get(player, options[0]),
                "reason": "台本",
            }

        options = properties["vote"]["enum"]
        vote = self.votes.get(player, options[0])
        if vote not in options:
            vote = options[0]

        if "co" in properties:
            co = self.cos.get(player, "村人")
            if co not in properties["co"]["enum"]:
                co = properties["co"]["enum"][0]
            claim_target = claim_result = "なし"
            if co == Role.SEER.jp:
                claim_target = properties["claim_target"]["enum"][0]
                claim_result = Role.WEREWOLF.jp
            return {
                "co": co,
                "claim_target": claim_target,
                "claim_result": claim_result,
                "suspect": properties["suspect"]["enum"][0],
                "vote": vote,
                "reason": "台本",
            }
        return {"vote": vote, "reason": "台本"}

    def _player(self, system: str) -> str:
        match = PLAYER_IN_SYSTEM.search(system)
        return match.group(1) if match else "?"


@pytest.fixture(scope="module")
def index():
    return StrategyIndex(ROOT)


def run(index, tmp_path, roles, votes=None, cos=None, targets=None, seed=1):
    settings = Settings(
        model="scripted",
        auto=True,
        seed=seed,
        say_rounds=1,
        fixed_roles=roles,
        log_dir=tmp_path,
    )
    client = ScriptedClient(votes=votes, cos=cos, targets=targets)
    engine = Engine(settings, client=client, index=index, root=str(ROOT))
    events = list(engine.run())
    return engine, events


def only(events, kind):
    return [e for e in events if isinstance(e, kind)]


def final(events) -> ev.GameOver:
    done = only(events, ev.GameOver)
    assert len(done) == 1
    return done[0]


# ---------------------------------------------------------------- 基本進行
def test_a_full_auto_game_completes(index, tmp_path):
    roles = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    engine, events = run(index, tmp_path, roles)
    done = final(events)
    assert done.outcome.camp in set(Camp)
    assert set(done.reveal) == set(ALL_PLAYERS)
    # 自動対局では人間への入力要求が出てはいけない。
    assert only(events, ev.Prompt) == []


def test_every_player_speaks_every_round(index, tmp_path):
    roles = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    engine, events = run(index, tmp_path, roles)
    speeches = only(events, ev.Speech)
    assert len(speeches) == len(ALL_PLAYERS)
    assert {s.speaker for s in speeches} == set(ALL_PLAYERS)
    assert all(s.text for s in speeches)


def test_the_role_set_is_announced_publicly(index, tmp_path):
    """人間だけが場の役職を知らされていなかった問題の回帰テスト。"""
    roles = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    engine, events = run(index, tmp_path, roles)
    setup = only(events, ev.Setup)[0]
    assert set(setup.roles_in_play) == {*roles, Role.MAYOR}


def test_a_log_pair_is_written(index, tmp_path):
    roles = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    engine, events = run(index, tmp_path, roles)
    assert engine.log.text_path.exists()
    assert engine.log.json_path.exists()
    payload = engine.log.json_path.read_text("utf-8")
    assert "ballots" in payload and "outcome" in payload


# ---------------------------------------------------------------- 同票と決選投票
def test_a_tie_triggers_exactly_one_runoff(index, tmp_path):
    """A と B に 2 票ずつ、C に 1 票で同票を作る。"""
    roles = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    votes = {"A": "B", "USER": "B", "B": "A", "C": "A", "D": "C"}
    engine, events = run(index, tmp_path, roles, votes=votes)

    runoffs = only(events, ev.RunoffStart)
    assert len(runoffs) == 1
    assert set(runoffs[0].candidates) == {"A", "B"}

    tallies = only(events, ev.VoteTally)
    assert len(tallies) == 2
    assert tallies[0].runoff is False and tallies[1].runoff is True


def test_the_runoff_only_offers_the_tied_candidates(index, tmp_path):
    roles = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    votes = {"A": "B", "USER": "B", "B": "A", "C": "A", "D": "C"}
    engine, events = run(index, tmp_path, roles, votes=votes)
    casts = only(events, ev.VoteCast)
    # 本投票 5 票 + 決選投票 5 票
    assert len(casts) == 10
    for cast in casts[5:]:
        assert cast.choice in {"A", "B", SKIP}


def test_skip_majority_does_not_trigger_a_runoff(index, tmp_path):
    roles = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    votes = {player: SKIP for player in ALL_PLAYERS}
    engine, events = run(index, tmp_path, roles, votes=votes)
    assert only(events, ev.RunoffStart) == []
    notices = only(events, ev.NoExecutionNotice)
    assert notices and "処刑なし" in notices[0].reason.value


# ---------------------------------------------------------------- 独裁者
def test_the_dictator_redirects_the_execution(index, tmp_path):
    roles = (Role.WEREWOLF, Role.DICTATOR, Role.SEER, Role.VILLAGER)
    engine, _ = run(index, tmp_path, roles, seed=1)
    dictator = engine.state.holder_of(Role.DICTATOR)
    victim = next(p for p in ALL_PLAYERS if p != dictator)

    votes = {player: dictator for player in ALL_PLAYERS if player != dictator}
    votes[dictator] = victim
    engine, events = run(index, tmp_path, roles, votes=votes, seed=1)

    fired = only(events, ev.DictatorFired)
    assert len(fired) == 1
    assert fired[0].dictator == dictator
    assert fired[0].redirected_to == victim
    executed = only(events, ev.Executed)
    assert executed and executed[0].player == victim


def test_a_dictator_voting_skip_leaves_nobody_executed(index, tmp_path):
    roles = (Role.WEREWOLF, Role.DICTATOR, Role.SEER, Role.VILLAGER)
    engine, _ = run(index, tmp_path, roles, seed=1)
    dictator = engine.state.holder_of(Role.DICTATOR)

    votes = {player: dictator for player in ALL_PLAYERS if player != dictator}
    votes[dictator] = SKIP
    engine, events = run(index, tmp_path, roles, votes=votes, seed=1)

    fired = only(events, ev.DictatorFired)
    assert fired and fired[0].redirected_to is None
    notices = only(events, ev.NoExecutionNotice)
    # 旧実装はこの経路を「同票」と表示していた。
    assert notices and notices[0].reason.value != "同票"


# ---------------------------------------------------------------- 狩人
def test_the_hunter_fires_when_nobody_is_executed(index, tmp_path):
    roles = (Role.WEREWOLF, Role.HUNTER, Role.SEER, Role.VILLAGER)
    engine, _ = run(index, tmp_path, roles, seed=1)
    hunter = engine.state.holder_of(Role.HUNTER)
    prey = next(p for p in ALL_PLAYERS if p != hunter)

    votes = {player: SKIP for player in ALL_PLAYERS}
    engine, events = run(
        index, tmp_path, roles, votes=votes, targets={hunter: prey}, seed=1
    )

    fired = only(events, ev.HunterFired)
    assert len(fired) == 1
    assert fired[0].hunter == hunter and fired[0].target == prey
    executed = only(events, ev.Executed)
    assert executed and executed[0].player == prey


def test_no_hunter_means_no_execution_stands(index, tmp_path):
    roles = (Role.WEREWOLF, Role.MADMAN, Role.SEER, Role.VILLAGER)
    votes = {player: SKIP for player in ALL_PLAYERS}
    engine, events = run(index, tmp_path, roles, votes=votes)
    assert only(events, ev.HunterFired) == []
    assert only(events, ev.Executed) == []
    assert final(events).outcome.camp is Camp.WEREWOLF


# ---------------------------------------------------------------- 夜と占い
def test_the_seer_gets_a_divination_result(index, tmp_path):
    roles = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    engine, events = run(index, tmp_path, roles)
    state = engine.state
    seer = state.holder_of(Role.SEER)
    assert state.divination is not None
    assert state.divination.seer == seer
    assert state.divination.target != seer
    expected = state.roles[state.divination.target].seen_as
    assert state.divination.seen == expected


def test_a_game_without_a_seer_still_runs(index, tmp_path):
    roles = (Role.WEREWOLF, Role.MADMAN, Role.HUNTER, Role.VILLAGER)
    engine, events = run(index, tmp_path, roles)
    assert engine.state.divination is None
    night = only(events, ev.NightResolved)
    assert night and "占い師" in night[0].public_line
    final(events)


# ---------------------------------------------------------------- 人間の入力
def test_the_human_is_prompted_in_the_expected_order(index, tmp_path):
    settings = Settings(
        model="scripted",
        auto=False,
        seed=1,
        say_rounds=1,
        fixed_roles=(Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER),
        log_dir=tmp_path,
    )
    client = ScriptedClient()
    engine = Engine(settings, client=client, index=index, root=str(ROOT))

    generator = engine.run()
    kinds: list[str] = []
    to_send = None
    while True:
        try:
            event = generator.send(to_send)
        except StopIteration:
            break
        to_send = None
        if isinstance(event, ev.Prompt):
            kinds.append(event.kind)
            if event.kind == "question":
                to_send = "done"
            elif event.kind == "speech":
                to_send = "私は村人です。"
            else:
                to_send = event.options[0]

    # 夜の占い先選択は人間が占い師を引いたときだけ、必ず発言より前に出る。
    assert kinds[0] in {"divine", "speech"}
    if "divine" in kinds:
        assert kinds.index("divine") < kinds.index("speech")
    assert kinds.index("speech") < kinds.index("question")
    assert kinds.index("question") < kinds.index("vote")
    assert kinds[-1] in {"vote", "runoff", "hunter"}


def test_the_human_can_hold_a_real_role_and_be_asked_to_divine(index, tmp_path):
    """旧実装では USER が村長固定で、この経路は到達不能な死コードだった。"""
    roles = (Role.WEREWOLF, Role.SEER, Role.HUNTER, Role.VILLAGER)
    seen_divine = False
    for seed in range(40):
        settings = Settings(
            model="scripted",
            auto=False,
            seed=seed,
            say_rounds=1,
            fixed_roles=roles,
            log_dir=tmp_path,
        )
        engine = Engine(
            settings, client=ScriptedClient(), index=index, root=str(ROOT)
        )
        generator = engine.run()
        to_send = None
        while True:
            try:
                event = generator.send(to_send)
            except StopIteration:
                break
            to_send = None
            if isinstance(event, ev.Prompt):
                if event.kind == "divine":
                    seen_divine = True
                to_send = (
                    "done"
                    if event.kind == "question"
                    else ("私は村人です。" if event.kind == "speech" else event.options[0])
                )
        if seen_divine:
            break
    assert seen_divine, "人間が占い師を引く配役が 40 シードで一度も出なかった"
