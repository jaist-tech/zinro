"""対局の進行。

``run()`` はイベントを ``yield`` するジェネレータで、人間の入力が必要な
ところでは ``Prompt`` を出して ``generator.send(value)`` で受け取る。
CLI と Web UI はこの 1 本の流れを描画するだけになる。

旧 ``run.py`` の ``main()`` は print と ``input()`` と LLM 呼び出しと
勝敗判定が 350 行に混ざっており、GUI からは subprocess 経由でしか
触れなかった。
"""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Generator, Iterable

from . import events as ev
from . import store
from .agent import Npc
from .config import Settings
from .decision import Decision
from .llm import BaseClient, make_client
from .logbook import GameLog
from .prompts import claims_table, rules_digest
from .roles import Role
from .rules import (
    Ballots,
    NoExecution,
    apply_dictator,
    assess_winner,
    assign_roles,
    divination_candidates,
    hunter_on_duty,
    resolve_divination,
    resolve_vote,
    select_roles,
)
from .state import (
    PHASE_DAY,
    PHASE_SETUP,
    PHASE_DONE,
    PHASE_NIGHT,
    PHASE_QUESTION,
    PHASE_RUNOFF,
    PHASE_VOTE,
    SKIP,
    GameState,
    PlayerId,
    Progress,
    Utterance,
)
from .strategy import StrategyIndex

LLM_PLAYERS: tuple[PlayerId, ...] = ("A", "B", "C", "D")
HUMAN_PLAYER: PlayerId = "USER"
ALL_PLAYERS: tuple[PlayerId, ...] = (*LLM_PLAYERS, HUMAN_PLAYER)

EventStream = Generator[ev.Event, Any, None]


class Engine:
    def __init__(
        self,
        settings: Settings,
        client: BaseClient | None = None,
        index: StrategyIndex | None = None,
        root: str | None = None,
        resume: store.SavedGame | None = None,
    ) -> None:
        self.settings = settings
        # ``client or ...`` は使わない。差し替えたクライアントが falsy でも
        # 黙って既定に戻ってしまう。
        self.client = client if client is not None else make_client(settings)
        # ``index or StrategyIndex(root)`` は使えない。StrategyIndex は __len__ を
        # 持つので、空の索引が falsy になって黙って差し替えられてしまう。
        self.index = index if index is not None else StrategyIndex(root)
        if not len(self.index):
            raise RuntimeError(
                f"戦略コーパスが見つかりません（{self.index.combos_dir}）。"
                "リポジトリ内から実行するか root を指定してください。"
            )
        self.rng = random.Random(settings.seed)
        self.npc = Npc(self.client, settings, self.index, self.rng, self._debug_sink)
        self.log: GameLog | None = None
        self.state: GameState | None = None
        self.progress = Progress()
        self._resume = resume
        self._started_at: datetime | None = None
        self._debug_lines: list[str] = []

    @property
    def game_id(self) -> str:
        return store.game_id(self.log.json_path) if self.log else ""

    # ------------------------------------------------------------ 保存
    def _save(self, *, outcome=None, executed: PlayerId | None = None) -> None:
        """いまの進行状況を書き出す。

        旧実装は終局時に 1 回だけ書いていたので、途中で落ちると記録が
        残らなかった（実測: .txt 13 件に対し .json 8 件）。
        """
        if self.log is None or self.state is None:
            return
        self.log.dump_json(
            store.snapshot(
                self.state,
                self.progress,
                self.settings,
                self.client.usage.summary(),
                outcome=outcome,
                executed=executed,
                started_at=self._started_at,
                debug=self._debug_lines if self.settings.debug else None,
            )
        )

    def _enter(self, phase: str) -> None:
        self.progress.phase = phase
        self._save()

    # ------------------------------------------------------------ 補助
    def _debug_sink(self, label: str, text: str) -> None:
        if self.settings.debug:
            self._debug_lines.append(f"[{label}] {text}")

    def _commit(self, player: PlayerId, decision: Decision) -> None:
        """決定のうち公開部分を ``Commitment`` に固定する。

        以降のラウンドで CO や占い報告を翻せなくなり、
        ``decision.parse_decision`` がラウンド間の一貫性を検査できる。
        """
        assert self.state is not None
        commitment = self.state.commitments[player]
        if decision.co and decision.co != commitment.co:
            commitment.note_co(decision.co)
        if decision.claim is not None:
            commitment.claim = decision.claim
        commitment.declared_vote = decision.vote

    def _record(self, round_no: int, speaker: PlayerId, text: str) -> None:
        assert self.state is not None and self.log is not None
        self.state.record(Utterance(round=round_no, speaker=speaker, text=text))
        self.log.write(f"{speaker}: {text}")

    # ------------------------------------------------------------ 本体
    # ------------------------------------------------------------ 立ち上げ
    def _bootstrap(self) -> Generator[ev.Event, Any, bool]:
        """新規に配役するか、保存から復元する。再開なら True を返す。"""
        if self._resume is not None:
            saved = self._resume
            self.state, self.progress = store.restore(saved.payload)
            cfg = saved.payload.get("settings") or {}
            # 周回数は保存側が正典。途中で設定を変えられると位置がずれる。
            self.settings = replace(
                self.settings,
                say_rounds=cfg.get("say_rounds", self.settings.say_rounds),
                auto=cfg.get("auto", self.settings.auto),
            )
            self.npc.settings = self.settings
            self.log = GameLog.reopen(saved.path)
            started = saved.payload.get("started_at")
            self._started_at = (
                datetime.fromisoformat(started) if started else datetime.now()
            )
            resumed = True
        else:
            settings = self.settings
            human = None if settings.auto else HUMAN_PLAYER
            selected = select_roles(
                self.rng,
                settings.fixed_roles,
                guarantee_wolf=settings.guarantee_wolf,
                must_include=settings.human_role if human else None,
            )
            roles = assign_roles(
                self.rng,
                ALL_PLAYERS,
                selected,
                human=human,
                human_role=settings.human_role if human else None,
            )
            self.state = GameState(
                players=ALL_PLAYERS,
                roles=roles,
                human=human,
                selected_roles=selected,
            )
            self.progress = Progress()
            self.log = GameLog(settings.log_dir)
            self._started_at = self.log.started_at
            self.log.write(f"# モデル: {settings.model}")
            self.log.write(
                f"# 役職: {', '.join(r.jp for r in selected)} + 村長"
            )
            if settings.seed is not None:
                self.log.write(f"# seed: {settings.seed}")
            resumed = False

        state = self.state
        yield ev.Setup(
            players=state.players,
            roles_in_play=(*state.selected_roles, Role.MAYOR),
            human=state.human,
            rules=rules_digest(state),
        )
        if state.human is not None:
            yield ev.RoleReveal(
                player=state.human,
                role=state.roles[state.human],
                secrets=state.secret_lines(state.human),
            )
        if not resumed:
            self._save()
        yield ev.Saved(game_id=self.game_id)
        return resumed

    def _replay(self, state: GameState) -> EventStream:
        """再開時に、これまでの発言と質問を流し直して画面を復元する。"""
        for utterance in state.transcript:
            yield ev.Speech(
                speaker=utterance.speaker,
                text=utterance.text,
                round=utterance.round,
                replayed=True,
            )
        for target, question, answer in state.questions:
            yield ev.Answer(
                responder=target, question=question, text=answer, replayed=True
            )

    # ------------------------------------------------------------ 本体
    def run(self) -> EventStream:
        self.client.preflight()
        resumed = yield from self._bootstrap()
        settings, state, progress = self.settings, self.state, self.progress

        # ---------------- 夜 ----------------
        if progress.phase == PHASE_SETUP:
            self.log.section("夜")
            self._enter(PHASE_NIGHT)
        yield from self._night(state)
        if progress.phase == PHASE_NIGHT:
            self.log.section("昼")
            self._enter(PHASE_DAY)

        disclosure = self._disclosure_lines(state)
        if disclosure:
            yield ev.Disclosure(disclosure)

        if resumed:
            yield from self._replay(state)
            yield ev.Resumed(
                game_id=self.game_id,
                phase=progress.phase,
                said=len(state.transcript),
            )

        # ---------------- 昼 ----------------
        if progress.phase == PHASE_DAY:
            seats = len(ALL_PLAYERS)
            start_round, start_index = progress.day_cursor(
                len(state.transcript), seats
            )
            for round_no in range(start_round, settings.say_rounds + 1):
                yield ev.RoundStart(round=round_no, total=settings.say_rounds)
                begin = start_index if round_no == start_round else 0
                for speaker in ALL_PLAYERS[begin:]:
                    if speaker == state.human:
                        text = yield ev.Prompt(
                            kind="speech",
                            message=f"[{speaker}] あなたの発言を入力してください",
                            free_text=True,
                        )
                        text = (text or "").strip() or "（無言）"
                        self._record(round_no, speaker, text)
                        self._save()
                        yield ev.Speech(
                            speaker=speaker, text=text, round=round_no
                        )
                    else:
                        yield from self._npc_turn(state, speaker, round_no)
            self._enter(PHASE_QUESTION)

        # ---------------- 質問 ----------------
        if progress.phase == PHASE_QUESTION:
            if state.human is not None and not progress.questions_done:
                yield from self._question_phase(state, state.human)
            progress.questions_done = True
            self.log.section("投票")
            self._enter(PHASE_VOTE)

        # ---------------- 投票 ----------------
        if progress.phase == PHASE_VOTE:
            yield from self._collect_votes(
                state, progress.ballots, ALL_PLAYERS, None
            )

        result = resolve_vote(progress.ballots)
        yield ev.VoteTally(result=result)
        self.log.write(f"[集計] {result.tally}")

        if result.needs_runoff and settings.runoff_on_tie:
            if progress.phase != PHASE_RUNOFF:
                self.log.section(f"決選投票（{', '.join(result.tied)}）")
                self._enter(PHASE_RUNOFF)
            yield ev.RunoffStart(candidates=result.tied)
            yield from self._collect_votes(
                state, progress.runoff_ballots, ALL_PLAYERS, list(result.tied)
            )
            result = resolve_vote(progress.runoff_ballots, after_runoff=True)
            yield ev.VoteTally(result=result, runoff=True)
            self.log.write(f"[決選集計] {result.tally}")

        executed = result.executed
        reason = result.reason

        # ---------------- 独裁者 ----------------
        # 独裁者の「投票先」には本投票の票を使う。決選投票は同票者だけに
        # 選択肢が絞られるため、そちらを使うとリダイレクト先が一意に定まって
        # しまい能力の意味がなくなる。
        effect = apply_dictator(executed, progress.ballots, state.roles)
        if effect is not None:
            yield ev.DictatorFired(
                dictator=effect.dictator, redirected_to=effect.redirected_to
            )
            self.log.write(
                f"【独裁者】{effect.dictator} が投票を無効化 → "
                f"{effect.redirected_to or '処刑なし'}"
            )
            executed = effect.redirected_to
            reason = None if executed else NoExecution.DICTATOR_NULLIFIED

        # ---------------- 狩人 ----------------
        if executed is None:
            yield ev.NoExecutionNotice(reason=reason or NoExecution.TIE)
            self.log.write(f"【処刑なし】{(reason or NoExecution.TIE).value}")
            hunter = hunter_on_duty(executed, state.roles)
            if hunter is not None:
                target = yield from self._hunter_turn(state, hunter, state.human)
                executed = target
                reason = None

        if executed is not None:
            yield ev.Executed(player=executed, role=state.roles[executed])
            self.log.write(f"【処刑】{executed}（{state.roles[executed].jp}）")

        outcome = assess_winner(executed, state.roles, reason)
        self.log.write(f"【決着】{outcome.label} — {outcome.detail}")
        self.log.section("種明かし")
        for player in ALL_PLAYERS:
            self.log.write(f"{player}: {state.roles[player].jp}")

        progress.phase = PHASE_DONE
        self._save(outcome=outcome, executed=executed)

        yield ev.GameOver(
            outcome=outcome,
            executed=executed,
            reveal={p: state.roles[p] for p in ALL_PLAYERS},
            log_path=str(self.log.text_path),
            usage=self.client.usage.summary(),
        )

    # ------------------------------------------------------------ 夜
    def _night(self, state: GameState) -> EventStream:
        """占いを解決する。

        再開時にもう一度呼ばれても占い直さない（``divination`` があれば
        結果を流すだけ）。同じ夜を二度実行すると結果が変わってしまう。
        """
        seer = state.holder_of(Role.SEER)
        if seer is None:
            yield ev.NightResolved("[夜] このゲームに占い師はいません。")
            return

        if state.divination is None:
            options = divination_candidates(state.players, seer)
            if seer == state.human:
                target = yield ev.Prompt(
                    kind="divine",
                    message="占う相手を選んでください",
                    options=options,
                )
                target = target if target in options else self.rng.choice(options)
            else:
                target = self.npc.choose_target(
                    state,
                    seer,
                    options,
                    "あなたは占い師です。夜のうちに 1 人を占います。"
                    "最も情報価値が高いと思う相手を選んでください。",
                )
            state.divination = resolve_divination(state.roles, seer, target)
            self.log.write("[夜] 占い師が占いを実行しました（対象は非公開）")
            self._save()

        private = state.divination.describe() if seer == state.human else None
        yield ev.NightResolved(
            "[夜] 占い師が 1 人を占いました（対象と結果は本人のみが知っています）",
            private,
        )

    def _disclosure_lines(self, state: GameState) -> list[str]:
        lines: list[str] = []
        for role, show in self.settings.disclose.items():
            if not show:
                continue
            holders = [p for p in state.players if state.roles[p] is role]
            lines.append(
                f"【{role.jp}】: {', '.join(holders) if holders else '（不在）'}"
            )
        return lines

    # ------------------------------------------------------------ NPC の手番
    def _npc_turn(
        self, state: GameState, speaker: PlayerId, round_no: int
    ) -> EventStream:
        yield ev.SpeechStart(speaker=speaker)
        decision = self.npc.decide(state, speaker, round_no)
        self._commit(speaker, decision)

        # ストリームは体感速度のためのプレビュー。確定テキストは検査後のもの。
        generator = self.npc.speak_iter(state, speaker, decision)
        text = ""
        while True:
            try:
                delta = next(generator)
            except StopIteration as stop:
                text = stop.value
                break
            yield ev.SpeechDelta(speaker=speaker, delta=delta)

        self._record(round_no, speaker, text)
        self.log.write(f"  [決定] {speaker}: {decision.describe()}")
        self._save()
        yield ev.Speech(
            speaker=speaker,
            text=text,
            round=round_no,
            decision=decision.describe(),
        )

    # ------------------------------------------------------------ 質問
    def _question_phase(self, state: GameState, human: PlayerId) -> EventStream:
        while True:
            raw = yield ev.Prompt(
                kind="question",
                message=(
                    "NPC に個別に質問できます。"
                    "何も入力せずに送信すると質問フェーズを終えます。"
                ),
                options=list(state.npcs()),
                free_text=True,
            )
            text = (raw or "").strip()
            if not text or text.lower() in {"done", "end", "終了", "skip"}:
                return
            target, _, question = text.partition(":")
            target, question = target.strip(), question.strip()
            if target not in state.npcs() or not question:
                yield ev.Note(
                    "形式が正しくありません。「A: あなたの役職は？」のように入力してください。"
                )
                continue
            answer = self.npc.answer(state, target, question, human)
            state.questions.append((target, question, answer))
            self.log.write(f"[質問] {human} → {target}: {question}")
            self.log.write(f"{target}: {answer}")
            self._save()
            yield ev.Answer(responder=target, question=question, text=answer)

    # ------------------------------------------------------------ 投票
    def _collect_votes(
        self,
        state: GameState,
        ballots: Ballots,
        voters: Iterable[PlayerId],
        restrict: list[PlayerId] | None,
    ) -> EventStream:
        # 既に投じられた票は保持し、まだの人にだけ聞く。再開時に
        # 同じ人へ二度聞かないための要。
        voters = [p for p in voters if p not in ballots]
        if not voters:
            return
        human = state.human

        note = (
            "これが最終投票です。処刑したい相手を選んでください。"
            if restrict is None
            else f"決選投票です。{', '.join(restrict)} のいずれかに投票してください。"
        )

        # 人間の票を先に取る（NPC の並列呼び出しを待たせないため）。
        if human in voters:
            options = self._vote_options(state, human, restrict)
            choice = yield ev.Prompt(
                kind="vote" if restrict is None else "runoff",
                message=note,
                options=options,
            )
            choice = choice if choice in options else options[0]
            ballots[human] = choice
            self.log.write(f"{human}: (vote) {choice}")
            self._save()
            yield ev.VoteCast(voter=human, choice=choice)

        npcs = [p for p in voters if p != human]
        tasks = []
        for player in npcs:
            options = self._vote_options(state, player, restrict)
            tasks.append(
                lambda p=player, o=options: (p, self.npc.revote(state, p, o, note))
            )
        # 4 人の投票は互いに独立なので並列化する。逐次だと待ち時間が 4 倍になる。
        for player, choice in self.client.map_parallel(tasks):
            ballots[player] = choice
            self.log.write(f"{player}: (vote) {choice}")
            # 1 票ごとに保存する。まとめて最後に書くと、途中で落ちたときに
            # 生成済みの票がすべて失われて聞き直しになる。
            self._save()
            yield ev.VoteCast(voter=player, choice=choice)

    def _vote_options(
        self, state: GameState, player: PlayerId, restrict: list[PlayerId] | None
    ) -> list[str]:
        if restrict is not None:
            options = [p for p in restrict if p != player]
            # 決選投票で候補が自分だけになる場合は棄権のみ。
            return options or [SKIP]
        return [*state.vote_options(player), SKIP]

    # ------------------------------------------------------------ 狩人
    def _hunter_turn(
        self, state: GameState, hunter: PlayerId, human: PlayerId | None
    ) -> Generator[ev.Event, Any, PlayerId]:
        options = sorted(state.alive - {hunter})
        if hunter == human:
            target = yield ev.Prompt(
                kind="hunter",
                message="狩人の能力で処刑する相手を選んでください",
                options=options,
            )
            target = target if target in options else self.rng.choice(options)
        else:
            target = self.npc.choose_target(
                state,
                hunter,
                options,
                "誰も処刑されませんでした。狩人の能力で 1 人を処刑できます。"
                "人狼だと思う相手を選んでください。",
            )
        self.log.write(f"【狩人】{hunter} が {target} を処刑")
        yield ev.HunterFired(hunter=hunter, target=target)
        return target


def drive(engine: Engine, responder) -> Iterable[ev.Event]:
    """``Prompt`` を ``responder`` で埋めながらイベントを流す同期ドライバ。

    ``responder(prompt) -> str`` を渡す。CLI はこれを使う。
    """
    generator = engine.run()
    to_send: Any = None
    while True:
        try:
            event = generator.send(to_send)
        except StopIteration:
            return
        to_send = None
        if isinstance(event, ev.Prompt):
            yield event
            to_send = responder(event)
        else:
            yield event
