// Engine event adapter. Never infer hidden roles from the public deck.
export function reduceEvents(events) {
  const state = {
    seats: [],
    human: null,
    role: null,
    privateInfo: [],
    phase: "idle",
    messages: [],
    speaker: null,
    rounds: 2,
    speeches: 0,
    centerCount: 2,
    cards: null,
    center: [],
    outcome: null,
    rules: "",
  };
  let live = null;
  for (const event of events) {
    switch (event.type) {
      case "Setup":
        Object.assign(state, {
          seats: event.seats,
          human: event.human,
          rules: event.rules,
          centerCount: event.center_count,
        });
        state.phase = "night";
        break;
      case "RoleReveal":
        state.role = event;
        break;
      case "PrivateInfo":
        state.privateInfo.push(...event.lines);
        break;
      case "Narration":
        if (["night", "day", "vote", "resolve", "reveal"].includes(event.kind))
          state.phase = event.kind === "resolve" ? "vote" : event.kind;
        state.messages.push({ kind: "gm", text: event.text });
        break;
      case "DiscussionStart":
        state.rounds = event.rounds;
        state.phase = "day";
        break;
      case "SpeechStart":
        live = { kind: "speech", speaker: event.speaker, text: "", live: true };
        state.messages.push(live);
        state.speaker = event.speaker;
        break;
      case "SpeechDelta":
        if (live && live.speaker === event.speaker) live.text += event.delta;
        break;
      case "Speech":
        if (live && live.speaker === event.speaker) {
          live.text = event.text;
          live.live = false;
        } else
          state.messages.push({
            kind: "speech",
            speaker: event.speaker,
            text: event.text,
          });
        live = null;
        state.speaker = null;
        state.speeches++;
        break;
      case "Prompt":
        state.speaker = event.kind === "speech" ? state.human : null;
        if (event.kind === "speech") state.phase = "day";
        else if (["vote", "runoff"].includes(event.kind)) state.phase = "vote";
        break;
      case "VotesRevealed":
        state.messages.push({ kind: "votes", ballots: event.ballots });
        break;
      case "Reveal":
        state.cards = event.cards;
        state.center = event.center;
        state.phase = "reveal";
        break;
      case "GameOver":
        state.outcome = event;
        state.phase = "reveal";
        state.speaker = null;
        state.messages.push({ kind: "result", ...event });
        break;
    }
  }
  return state;
}
