"""進行。線下の GM（司会）の役をする。

``run()`` はイベントを ``yield`` するジェネレータ。人間の入力が必要なところでは
``Prompt`` を出し、``generator.send(value)`` で答えを受け取る。UI はこの流れを
描画するだけで、進行のロジックは持たない。

流れは実際の卓と同じ:

1. カードを配り、人間は自分のカードを確認する
2. 夜。GM が役職を順番に呼び、呼ばれた人だけが行動する（呼びかけは役職が
   場にいなくても行う）
3. 朝。座席順に全員が話す。これを決めた周回数だけ繰り返す
4. 全員が同時に指を差す。変種によっては決選投票や処刑後の能力がある
5. 全員がカードを表にし、勝敗を告げる
"""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import datetime
from typing import Any, Generator

from ..config import Settings
from ..llm import BaseClient, LLMError, make_client
from ..logbook import GameLog
from ..rules import make_ruleset
from . import events as ev
from . import store
from .agent import Npc
from .ruleset import Outcome, Resolution, Ruleset, Step, StepResult
from .table import (
    PHASE_AFTERMATH,
    PHASE_DAY,
    PHASE_DONE,
    PHASE_NIGHT,
    PHASE_RUNOFF,
    PHASE_SETUP,
    PHASE_VOTE,
    PlayerName,
    Seat,
    Table,
    mentioned,
)

#: 座席の名前。人間の席も同じ列から抽選で決まる。旧版の「USER」のように
#: 人間だけが異質な名前を持つと、LLM が根拠なくその席を疑う。
NAMES: tuple[str, ...] = ("A", "B", "C", "D", "E", "F", "G", "H")
EventStream = Generator[ev.Event, Any, None]


class Engine:
    def __init__(
        self,
        settings: Settings,
        client: BaseClient | None = None,
        resume: store.SavedGame | None = None,
        rules: Ruleset | None = None,
    ) -> None:
        if resume is not None:
            cfg = resume.payload.get("settings") or {}
            settings = replace(
                settings,
                ruleset=cfg.get("ruleset", settings.ruleset),
                ruleset_options=cfg.get("ruleset_options", settings.ruleset_options),
                talk_rounds=cfg.get("talk_rounds", settings.talk_rounds),
                language=cfg.get("language", "ja"),
                auto=cfg.get("auto", settings.auto),
                seed=cfg.get("seed", settings.seed),
            )
        self.settings = settings
        self.rules = rules if rules is not None else make_ruleset(settings.ruleset, settings.ruleset_options)
        self.client = client if client is not None else make_client(settings)
        self.rng = random.Random(settings.seed)
        self.npc = Npc(self.client, settings, self.rules, self.rng, self._debug_sink)
        self.log: GameLog | None = None
        self.table: Table | None = None
        self.resolution: Resolution | None = None
        self.outcome: Outcome | None = None
        self._resume = resume
        self._started_at: datetime | None = None
        self._debug_lines: list[str] = []

    # ---------------------------------------------------------------- 補助
    @property
    def game_id(self) -> str:
        return store.game_id(self.log.json_path) if self.log else ""

    def _debug_sink(self, label: str, text: str) -> None:
        if self.settings.debug:
            self._debug_lines.append(f"[{label}] {text}")

    def _save(self) -> None:
        if self.log is None or self.table is None:
            return
        self.log.dump_json(
            store.snapshot(
                self.table,
                self.settings,
                self.client.usage.summary(),
                resolution=self.resolution,
                outcome=self.outcome,
                started_at=self._started_at,
                debug=self._debug_lines if self.settings.debug else None,
            )
        )

    def _gm(self, text: str, kind: str = "gm") -> ev.Narration:
        """GM の言葉。卓の記録に残し、ログに書き、イベントにして返す。"""
        assert self.table is not None and self.log is not None
        self.table.announce(text)
        self.log.write(f"GM: {text}")
        return ev.Narration(text=text, kind=kind)

    def _phase(self, phase: str) -> None:
        assert self.table is not None
        self.table.phase = phase
        self._save()

    def _card_names(self, cards: dict[PlayerName, str]) -> dict[PlayerName, str]:
        return {n: self.rules.role_name(r) for n, r in cards.items()}

    # ---------------------------------------------------------------- 立ち上げ
    def _make_seats(self) -> tuple[Seat, ...]:
        names = list(NAMES[: self.rules.seats])
        human_index = None if self.settings.auto else self.rng.randrange(len(names))
        return tuple(
            Seat(name=n, controller="human" if i == human_index else "npc")
            for i, n in enumerate(names)
        )

    def _bootstrap(self) -> Generator[ev.Event, Any, bool]:
        if self._resume is not None:
            self.table = store.restore(self._resume.payload)
            self.log = GameLog.reopen(self._resume.path)
            started = self._resume.payload.get("started_at")
            self._started_at = datetime.fromisoformat(started) if started else datetime.now()
            resumed = True
        else:
            seats = self._make_seats()
            deal = self.rules.deal(self.rng, seats)
            self.table = Table(
                ruleset=self.rules.id,
                seats=seats,
                dealt=deal.cards,
                center_dealt=tuple(deal.center),
            )
            self.log = GameLog(self.settings.log_dir)
            self._started_at = self.log.started_at
            self.log.write(f"# {self.rules.title} / モデル: {self.settings.model}")
            self.log.write(f"# カード: {', '.join(self.rules.deck_names(self.table))}")
            if self.settings.seed is not None:
                self.log.write(f"# seed: {self.settings.seed}")
            resumed = False

        table = self.table
        human = table.human
        yield ev.Setup(
            ruleset=self.rules.id,
            title=self.rules.title,
            seats=[{"name": s.name, "controller": s.controller} for s in table.seats],
            deck=self.rules.deck_names(table),
            center_count=len(table.center_dealt),
            human=human.name if human else None,
            rules=self.rules.rules_text(table),
        )
        if human is not None:
            yield ev.RoleReveal(
                player=human.name,
                role=self.rules.role_name(table.dealt[human.name]),
                lines=self.rules.brief(table, human.name),
            )
            if resumed and table.facts[human.name]:
                yield ev.PrivateInfo(human.name, [f.text for f in table.facts[human.name]])
        if not resumed:
            self._save()
        yield ev.Saved(game_id=self.game_id)
        return resumed

    # ---------------------------------------------------------------- 本体
    def run(self) -> EventStream:
        self.client.preflight()
        resumed = yield from self._bootstrap()
        table = self.table
        assert table is not None and self.log is not None
        start_phase = table.phase

        # ---------------- 夜 ----------------
        if table.phase == PHASE_SETUP:
            yield self._gm("それでは夜になります。全員、目を閉じてください。", "night")
            self._phase(PHASE_NIGHT)
        if table.phase == PHASE_NIGHT:
            for index, step in enumerate(self.rules.night_steps(table)):
                if index < table.night_done:
                    continue
                yield from self._run_step(step, "night")
                table.night_done += 1
                self._save()
            yield self._gm("朝になりました。全員、目を開けてください。", "day")
            self._phase(PHASE_DAY)

        # 昼以降から再開したなら、これまでの会話を流し直して画面を復元する。
        if resumed and start_phase not in (PHASE_SETUP, PHASE_NIGHT):
            for u in table.transcript:
                yield ev.Speech(speaker=u.speaker, text=u.text, index=u.index, replayed=True)
            yield ev.Resumed(game_id=self.game_id, phase=start_phase)

        # ---------------- 昼 ----------------
        if table.phase == PHASE_DAY:
            if start_phase != PHASE_DAY:
                yield self._gm("それでは話し合いを始めてください。", "day")
            yield from self._discussion()
            yield self._gm("話し合いはここまでです。", "vote")
            self._phase(PHASE_VOTE)

        # ---------------- 投票 ----------------
        resolution: Resolution | None = None
        if table.phase == PHASE_VOTE:
            yield self._gm("それでは投票です。指差す相手を決めてください。3、2、1、どうぞ。", "vote")
            yield from self._collect(table.ballots, restrict=(), runoff=False)
            yield ev.VotesRevealed(ballots=dict(table.ballots))
            resolution = self.rules.resolve(table, table.ballots)
            self._phase(PHASE_RUNOFF if resolution.runoff else PHASE_AFTERMATH)

        if table.phase == PHASE_RUNOFF:
            first = self.rules.resolve(table, table.ballots)
            for line in first.lines:
                yield self._gm(line, "vote")
            yield ev.RunoffStart(candidates=list(first.runoff))
            yield from self._collect(table.runoff_ballots, restrict=first.runoff, runoff=True)
            yield ev.VotesRevealed(ballots=dict(table.runoff_ballots), runoff=True)
            resolution = self.rules.resolve(table, table.runoff_ballots, runoff=True)
            self._phase(PHASE_AFTERMATH)

        # ---------------- 処刑の解決 ----------------
        if resolution is None:
            resolution = (
                self.rules.resolve(table, table.runoff_ballots, runoff=True)
                if table.runoff_ballots
                else self.rules.resolve(table, table.ballots)
            )
        for line in resolution.lines:
            yield self._gm(line, "resolve")
        if resolution.followup is not None:
            result = yield from self._run_step(resolution.followup, "aftermath")
            if result.resolution is not None:
                for line in result.resolution.lines[len(resolution.lines):]:
                    yield self._gm(line, "resolve")
                resolution = result.resolution
        self.resolution = resolution
        yield ev.Resolved(
            tally=dict(resolution.tally),
            eliminated=list(resolution.eliminated),
            lines=list(resolution.lines),
        )

        # ---------------- 種明かし ----------------
        self.outcome = self.rules.outcome(table, resolution)
        yield self._gm("それでは全員、カードを表にしてください。", "reveal")
        yield ev.Reveal(
            cards=self._card_names(table.cards),
            dealt=self._card_names(table.dealt),
            center=[self.rules.role_name(r) for r in table.center],
        )
        for n in table.names:
            moved = "" if table.cards[n] == table.dealt[n] else f"（配られたのは {self.rules.role_name(table.dealt[n])}）"
            self.log.write(f"[カード] {n}: {self.rules.role_name(table.cards[n])}{moved}")
        for line in self.rules.epilogue(table):
            yield self._gm(line, "reveal")
        self.log.write(f"【決着】{self.outcome.headline} — {self.outcome.detail}")
        self._phase(PHASE_DONE)
        yield ev.GameOver(
            headline=self.outcome.headline,
            detail=self.outcome.detail,
            winners=list(self.outcome.winners),
            log_path=str(self.log.text_path),
            usage=self.client.usage.summary(),
        )

    # ---------------------------------------------------------------- 手順
    def _run_step(self, step: Step, kind: str) -> Generator[ev.Event, Any, StepResult]:
        table = self.table
        assert table is not None and self.log is not None
        yield self._gm(step.title, kind)
        choice: str | None = None
        if step.actor is not None and step.options:
            if table.is_human(step.actor):
                answer = yield ev.Prompt(kind="step", message=step.instruction, options=list(step.options))
                choice = answer if answer in step.options else step.options[0]
            else:
                choice = self.npc.choose(table, step)
        result = step.apply(table, choice)
        if step.actor is not None:
            self.log.write(f"  [{step.id}] {step.actor}: {choice if choice is not None else '—'}")
        for fact in result.facts:
            self.log.write(f"    ({fact.owner or step.actor} だけが知る) {fact.text}")
        for line in result.announce:
            yield self._gm(line, kind)
        # 人狼の顔合わせのように、1 つの手順が行動者以外にも事実を告げることがある。
        for owner in dict.fromkeys(f.owner or step.actor for f in result.facts):
            if owner is not None and table.is_human(owner):
                lines = [f.text for f in result.facts if (f.owner or step.actor) == owner]
                yield ev.PrivateInfo(player=owner, lines=lines)
        return result

    # ---------------------------------------------------------------- 話し合い
    def _discussion(self) -> EventStream:
        """座席順に全員が話す。これを ``talk_rounds`` 周。

        進行位置は発言数から導く（座席数で割った商が周、余りが次の話者）ので、
        途中で落ちても同じ所から続く。
        """
        table = self.table
        assert table is not None
        names = table.names
        rounds = self.settings.talk_rounds
        yield ev.DiscussionStart(rounds=rounds)
        for index in range(len(table.transcript), rounds * len(names)):
            round_no, seat = divmod(index, len(names))
            if seat == 0 and round_no > 0:
                yield self._gm(f"{round_no + 1} 周目です。もう一度、順番に話してください。", "day")
            speaker = names[seat]
            if table.is_human(speaker):
                answer = yield ev.Prompt(
                    kind="speech",
                    message=self._speech_message(speaker),
                    free_text=True,
                    optional=True,
                )
                yield from self._human_speech(speaker, (answer or "").strip() or "（無言）")
            else:
                yield from self._npc_turn(speaker)

    def _speech_message(self, human: PlayerName) -> str:
        last = self.table.last_utterance() if self.table else None
        if last is not None and human in last.addressed:
            return f"{human}（あなた）の番です。{last.speaker} があなたに話しかけています。"
        return f"{human}（あなた）の番です。発言を入力してください。"

    def _human_speech(self, name: PlayerName, text: str) -> EventStream:
        table = self.table
        assert table is not None and self.log is not None
        claim = self.npc.extract_claim(table, name, text)
        utterance = table.record(name, text, claim=claim, addressed=mentioned(text, table.names, name))
        self.log.write(f"{name}: {text}")
        if claim is not None:
            self.log.write(f"  [主張] {self.rules.describe_claim(claim)}")
        self._save()
        yield ev.Speech(
            speaker=name,
            text=text,
            index=utterance.index,
            claim=self.rules.describe_claim(claim) if claim else None,
        )

    def _npc_turn(self, speaker: PlayerName) -> EventStream:
        table = self.table
        assert table is not None and self.log is not None
        yield ev.SpeechStart(speaker=speaker)
        generator = self.npc.speak_iter(table, speaker)
        while True:
            try:
                delta = next(generator)
            except StopIteration as stop:
                text, claim = stop.value
                break
            yield ev.SpeechDelta(speaker=speaker, delta=delta)
        # 1 回も成功していないのに代替手で進むと、偽物の対局が最後まで流れてしまう。
        if self.client.usage.calls == 0 and self.client.usage.failures:
            raise LLMError(f"LLM への呼び出しがすべて失敗しています: {self.npc.last_error}")
        utterance = table.record(
            speaker, text, claim=claim, addressed=mentioned(text, table.names, speaker)
        )
        self.log.write(f"{speaker}: {text}")
        if claim is not None:
            self.log.write(f"  [主張] {self.rules.describe_claim(claim)}")
        self._save()
        yield ev.Speech(
            speaker=speaker,
            text=text,
            index=utterance.index,
            claim=self.rules.describe_claim(claim) if claim else None,
        )

    # ---------------------------------------------------------------- 投票
    def _collect(
        self,
        ballots: dict[PlayerName, str],
        *,
        restrict: tuple[PlayerName, ...],
        runoff: bool,
    ) -> EventStream:
        table = self.table
        assert table is not None and self.log is not None
        voters = [n for n in table.names if n not in ballots]
        if not voters:
            return
        human = table.human
        if human is not None and human.name in voters:
            options = self.rules.vote_options(table, human.name, restrict)
            answer = yield ev.Prompt(
                kind="runoff" if runoff else "vote",
                message=(
                    f"{human.name}（あなた）は誰を指差しますか。"
                    if not runoff
                    else f"決選投票です。{human.name}（あなた）は {'、'.join(options)} から選んでください。"
                ),
                options=options,
            )
            ballots[human.name] = answer if answer in options else options[0]
            self._save()

        npcs = [n for n in voters if human is None or n != human.name]
        tasks = []
        for name in npcs:
            options = self.rules.vote_options(table, name, restrict)
            tasks.append(lambda n=name, o=options: (n, self.npc.vote(table, n, o, runoff=runoff)))
        # 投票は互いに独立なので並列に呼ぶ。線下の「同時に指差す」に相当する。
        for name, choice in self.client.map_parallel(tasks):
            ballots[name] = choice
            self._save()
        label = "決選投票" if runoff else "投票"
        for voter in table.names:
            if voter in ballots:
                self.log.write(f"[{label}] {voter} → {ballots[voter]}")


def drive(engine: Engine, responder) -> Iterable[ev.Event]:
    """``Prompt`` を ``responder(prompt) -> str`` で埋めながらイベントを流す。CLI 用。"""
    generator = engine.run()
    to_send: Any = None
    while True:
        try:
            event = generator.send(to_send)
        except StopIteration:
            return
        to_send = None
        yield event
        if isinstance(event, ev.Prompt):
            to_send = responder(event)
