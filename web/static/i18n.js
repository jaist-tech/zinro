// Japanese is the source locale. Every interface key has all three translations.
export const dictionaries = {
  ja: {
    brandSubtitle: "ワンナイト人狼",
    play: "対局",
    history: "対局の記録",
    rules: "遊び方",
    settings: "対局設定",
    night: "夜",
    discussion: "話し合い",
    vote: "投票",
    reveal: "種明かし",
    centerCards: "中央のカード",
    yourCard: "あなたのカード",
    onlyYou: "あなただけに公開",
    tableTalk: "卓の会話",
    start: "テーブルにつく",
    startNote: "5 人で遊ぶ、一夜だけの推理劇。",
    yourSpeech: "あなたの発言",
    speechPlaceholder: "あなたの推理を聞かせてください…",
    pass: "発言を見送る",
    send: "発言する",
    keyboard: "Ctrl / ⌘ + Enter で送信",
    choose: "行動を選択",
    confirm: "選択を確定",
    again: "もう一度、同じ卓で",
    pause: "保存して席を離れる",
    footer: "一夜の嘘、一生の名推理。",
    connecting: "接続しています",
    connected: "テーブルに接続済み",
    disconnected: "再接続しています…",
    close: "閉じる",
    variant: "ルール",
    standard: "ワンナイト人狼",
    classic: "クラシック",
    rounds: "話し合いの回数",
    deck: "カード構成",
    standardDeck: "標準 · 人狼 2 / 占い師 1 / 怪盗 1 / 村人 3",
    noRobber: "怪盗なし",
    withTanner: "吊人入り",
    preferredRole: "希望する役職",
    random: "おまかせ",
    gameLanguage: "AI の会話言語",
    seed: "シード（任意）",
    aiConnection: "AI の接続設定",
    provider: "プロバイダー",
    model: "モデル",
    geminiDefault:
      "Gemini の接続先を設定しました。API キーを入力して接続を確認してください。",
    modelId: "モデル ID（手動入力）",
    manualModel: "手動入力…",
    modelHint:
      "モデル候補は自動で取得します。接続先を変更すると、その接続先のモデルを選択します。",
    noModels:
      "接続できましたが候補はありません。モデル ID を手動で入力してください。",
    customApi: "カスタム API",
    baseUrl: "接続先 URL",
    apiKey: "API キー（必要な場合のみ）",
    checkConnection: "接続を確認",
    begin: "この設定で始める",
    languageNote:
      "表示言語はいつでも変更できます。対局中の会話言語は変わりません。司会・ルールの原文は日本語で表示される場合があります。",
    exactRules: "この対局のルール原文",
    historyNote:
      "途中の対局は続きから。終わった夜は、すべての秘密を振り返れます。",
    pauseTitle: "いったん席を離れますか？",
    pauseText: "進行状況は保存されます。「対局の記録」から再開できます。",
    cancel: "戻る",
    skipToAction: "操作へ移動",
    hideRole: "カードを隠す / 表示",
    nightInfo: "夜に知ったこと",
    newMessages: "新しい発言を見る",
    idleTitle: "夜が明けるまで、秘密をひとつ。",
    idleSubtitle: "あなたと、4 人の AI。言葉を頼りに、真実へ。",
    nightTitle: "静かな夜に、運命が動く。",
    dayTitle: "夜が明けた。嘘つきは、誰だ。",
    voteTitle: "あなたの一票が、夜を終わらせる。",
    revealTitle: "すべての秘密が、いま明かされる。",
    idle: "待機中",
    thinking: "AI が考えています…",
    yourTurn: "あなたの番です",
    finished: "対局終了",
    paused: "保存済み",
    emptyTitle: "物語は、まだ静かなまま。",
    emptyText:
      "カードが配られると、今夜の物語が始まります。誰の言葉を信じるかは、あなた次第。",
    roleEmpty: "まだ、秘密のまま。",
    roleEmptyText: "対局を始めると、あなただけに役職が届きます。",
    roleHidden: "カードを隠しています",
    roleHiddenText: "目のアイコンから確認できます。",
    you: "あなた",
    waiting: "着席済み",
    speaking: "発言中",
    unknown: "非公開",
    round: "第 {current} / {total} ラウンド",
    seatLabel: "あなたは {seat}",
    confirmVote: "この相手に投票",
    choiceHint: "対象を選び、確定してください。",
    speechHint: "あなたの番です。推理を話すか、発言を見送れます。",
    busyHint: "次の進行を待っています。",
    endedHint: "今夜の対局は終了しました。",
    stoppedHint: "対局を保存しました。記録から続きを遊べます。",
    newGameHint: "設定から、次の一夜を始めましょう。",
    emptyHistory: "まだ記録がありません。最初の対局を始めてみましょう。",
    resume: "再開する",
    review: "振り返る",
    loading: "読み込み中…",
    checking: "接続を確認しています…",
    modelFound: "接続できました。{count} 個のモデルが見つかりました。",
    connection_failed:
      "接続できません。URL・モデル・API キーを確認してください。",
    stale_reply: "進行が更新されました。最新の選択肢を確認してください。",
    game_active: "進行中の対局があります。先に保存して席を離れてください。",
    invalid_choice: "選択肢から選んでください。",
    game_not_found: "対局が見つかりません。",
    game_finished: "この対局は終了しています。",
    resume_to_view: "秘密を守るため、途中の対局は再開して確認してください。",
    networkError: "通信に失敗しました。接続を確認してもう一度お試しください。",
    errorHelp:
      "接続設定を確認してください。保存済みの対局は記録から再開できます。",
    winners: "勝者",
    ballots: "投票結果",
    noOne: "なし",
    rulesEmpty: "対局を始めると、この対局に適用されるルールが表示されます。",
    rulesBody: [
      [
        "01 · カードを受け取る",
        "あなたと 4 人の AI に、ひとつずつ役職が配られます。標準ルールでは、余った 2 枚を中央に伏せます。",
      ],
      [
        "02 · 夜の行動",
        "役職の能力に従い、カードを見たり交換したりします。夜に得た情報は、あなただけの秘密です。",
      ],
      [
        "03 · 話し合いと投票",
        "全員が席順に話します。発言を比べ、投票する相手を選んでください。自分には投票できません。",
      ],
      [
        "04 · 種明かし",
        "最多票の人が処刑され、同数なら全員。2 票以上の人がいなければ処刑なし。朝のカードで勝敗が決まります。クラシックでは決選投票などが加わります。",
      ],
    ],
  },
  zh: {
    brandSubtitle: "一夜人狼",
    play: "对局",
    history: "对局记录",
    rules: "玩法说明",
    settings: "对局设置",
    night: "夜晚",
    discussion: "讨论",
    vote: "投票",
    reveal: "揭晓",
    centerCards: "中央身份牌",
    yourCard: "你的身份牌",
    onlyYou: "仅你可见",
    tableTalk: "牌桌上的对话",
    start: "入座，开启一夜",
    startNote: "你与四位 AI，一场只持续一夜的推理。",
    yourSpeech: "你的发言",
    speechPlaceholder: "说出你的推理…",
    pass: "跳过发言",
    send: "发送发言",
    keyboard: "Ctrl / ⌘ + Enter 发送",
    choose: "选择行动",
    confirm: "确认选择",
    again: "再来一局",
    pause: "保存并离开",
    footer: "一夜的谎言，难忘的推理。",
    connecting: "正在连接",
    connected: "已连接牌桌",
    disconnected: "正在重新连接…",
    close: "关闭",
    variant: "规则",
    standard: "一夜人狼",
    classic: "经典模式",
    rounds: "讨论轮数",
    deck: "身份牌配置",
    standardDeck: "标准 · 狼人 2 / 占卜师 1 / 强盗 1 / 村民 3",
    noRobber: "无强盗",
    withTanner: "含皮匠",
    preferredRole: "期望身份",
    random: "随机分配",
    gameLanguage: "AI 对话语言",
    seed: "随机种子（可选）",
    aiConnection: "AI 连接设置",
    provider: "服务提供方",
    model: "模型",
    geminiDefault: "已默认选择 Gemini。请填写 API 密钥后测试连接。",
    modelId: "模型 ID（手动输入）",
    manualModel: "手动输入…",
    modelHint: "自动加载模型列表，切换服务时自动选择该服务的可用模型。",
    noModels: "连接成功，但未返回模型列表，请手动填写模型 ID。",
    customApi: "自定义 API",
    baseUrl: "服务地址",
    apiKey: "API 密钥（如有需要）",
    checkConnection: "测试连接",
    begin: "按此设置开始",
    languageNote:
      "界面语言可随时切换，对局中的对话语言保持不变。主持人和规则原文可能仍以日语显示。",
    exactRules: "本局规则原文",
    historyNote: "未结束的对局可以继续；已结束的对局可以查看全部秘密。",
    pauseTitle: "暂时离开牌桌？",
    pauseText: "对局进度将保存，你可以从“对局记录”继续。",
    cancel: "返回",
    skipToAction: "跳转到操作区",
    hideRole: "隐藏 / 显示身份",
    nightInfo: "夜间获得的信息",
    newMessages: "查看新发言",
    idleTitle: "天亮之前，守住一个秘密。",
    idleSubtitle: "你与四位 AI，凭借言语接近真相。",
    nightTitle: "安静的夜里，命运悄然改变。",
    dayTitle: "天亮了，谁在说谎？",
    voteTitle: "你的一票，将结束这一夜。",
    revealTitle: "所有的秘密，此刻揭晓。",
    idle: "等待入座",
    thinking: "AI 正在思考…",
    yourTurn: "轮到你了",
    finished: "对局结束",
    paused: "已保存",
    emptyTitle: "故事，还未打破寂静。",
    emptyText: "发出身份牌，今夜的故事就将开始。相信谁的言语，由你决定。",
    roleEmpty: "身份，仍是秘密。",
    roleEmptyText: "开始对局后，你将收到仅自己可见的身份。",
    roleHidden: "身份已隐藏",
    roleHiddenText: "点击眼睛图标重新查看。",
    you: "你",
    waiting: "已入座",
    speaking: "正在发言",
    unknown: "未公开",
    round: "第 {current} / {total} 轮",
    seatLabel: "你的座位是 {seat}",
    confirmVote: "确认投给此玩家",
    choiceHint: "选择目标，然后确认行动。",
    speechHint: "轮到你了。可以发表推理，也可以跳过。",
    busyHint: "正在等待下一步…",
    endedHint: "今夜的对局已经结束。",
    stoppedHint: "对局已保存，可以从记录中继续。",
    newGameHint: "打开设置，开始新的一夜。",
    emptyHistory: "暂无记录，开始第一局吧。",
    resume: "继续对局",
    review: "查看复盘",
    loading: "正在加载…",
    checking: "正在测试连接…",
    modelFound: "连接成功，找到 {count} 个模型。",
    connection_failed: "连接失败，请检查地址、模型和 API 密钥。",
    stale_reply: "对局已更新，请重新查看当前选项。",
    game_active: "已有正在进行的对局，请先保存并离开。",
    invalid_choice: "请选择有效选项。",
    game_not_found: "找不到该对局。",
    game_finished: "该对局已结束。",
    resume_to_view: "为保护秘密，请恢复未结束的对局后查看。",
    networkError: "网络连接失败，请检查后重试。",
    errorHelp: "请检查连接设置，已保存的对局可以从记录恢复。",
    winners: "胜者",
    ballots: "投票结果",
    noOne: "无",
    rulesEmpty: "开始对局后，这里会显示本局适用的规则。",
    rulesBody: [
      [
        "01 · 领取身份",
        "你与四位 AI 分别获得一张身份牌。标准规则中，剩余两张牌扣在桌面中央。",
      ],
      [
        "02 · 夜间行动",
        "根据身份能力查看或交换卡牌。夜晚获得的信息只有你知道。",
      ],
      [
        "03 · 讨论与投票",
        "所有玩家按座位顺序发言。对比各自说法，选择投票目标。不能投给自己。",
      ],
      [
        "04 · 真相揭晓",
        "最高票玩家出局，同票则全部出局。无人获得两票则无人出局，按天亮时的身份判定胜负。经典模式含决选投票等不同规则。",
      ],
    ],
  },
  en: {
    brandSubtitle: "One Night Werewolf",
    play: "Play",
    history: "History",
    rules: "How to play",
    settings: "Game settings",
    night: "Night",
    discussion: "Discussion",
    vote: "Vote",
    reveal: "Reveal",
    centerCards: "Center cards",
    yourCard: "Your private card",
    onlyYou: "Only you can see this",
    tableTalk: "Table talk",
    start: "Take your seat",
    startNote: "You, four AI players, and one night of deduction.",
    yourSpeech: "Your message",
    speechPlaceholder: "Share your suspicions…",
    pass: "Pass this turn",
    send: "Speak",
    keyboard: "Ctrl / ⌘ + Enter to send",
    choose: "Choose an action",
    confirm: "Confirm choice",
    again: "Play another night",
    pause: "Save and leave",
    footer: "One night. A thousand little lies.",
    connecting: "Connecting",
    connected: "Connected to the table",
    disconnected: "Reconnecting…",
    close: "Close",
    variant: "Ruleset",
    standard: "One Night Werewolf",
    classic: "Classic",
    rounds: "Discussion rounds",
    deck: "Card deck",
    standardDeck: "Standard · 2 wolves / 1 seer / 1 robber / 3 villagers",
    noRobber: "Without robber",
    withTanner: "With tanner",
    preferredRole: "Preferred role",
    random: "Surprise me",
    gameLanguage: "AI conversation language",
    seed: "Random seed (optional)",
    aiConnection: "AI connection",
    provider: "Provider",
    model: "Model",
    geminiDefault:
      "Gemini is selected by default. Enter your API key and test the connection.",
    modelId: "Model ID (manual entry)",
    manualModel: "Enter manually…",
    modelHint:
      "Models load automatically. Changing the connection selects an available model for that service.",
    noModels:
      "Connected, but no models were listed. Enter a model ID manually.",
    customApi: "Custom API",
    baseUrl: "Endpoint URL",
    apiKey: "API key (if required)",
    checkConnection: "Test connection",
    begin: "Start this night",
    languageNote:
      "You can change the interface language at any time. The conversation language stays fixed during a game. Some narrator and original rule text remains in Japanese.",
    exactRules: "Original rules for this game",
    historyNote:
      "Resume an unfinished night, or revisit every secret of a completed game.",
    pauseTitle: "Leave the table for now?",
    pauseText:
      "Your progress is saved. Resume from History whenever you are ready.",
    cancel: "Go back",
    skipToAction: "Skip to actions",
    hideRole: "Hide / show your card",
    nightInfo: "What you learned at night",
    newMessages: "See new messages",
    idleTitle: "One night. One secret to keep.",
    idleSubtitle: "You and four AI players. Follow the words to the truth.",
    nightTitle: "In the quiet, fortunes change.",
    dayTitle: "Dawn has come. Who is lying?",
    voteTitle: "Your vote brings the night to an end.",
    revealTitle: "Every secret comes to light.",
    idle: "Waiting",
    thinking: "AI is thinking…",
    yourTurn: "Your turn",
    finished: "Game over",
    paused: "Saved",
    emptyTitle: "The story is still unwritten.",
    emptyText:
      "Once the cards are dealt, the night begins. Whose words you trust is up to you.",
    roleEmpty: "Still a secret.",
    roleEmptyText: "Start a game to receive your private role.",
    roleHidden: "Your card is hidden",
    roleHiddenText: "Use the eye button to reveal it.",
    you: "You",
    waiting: "Seated",
    speaking: "Speaking",
    unknown: "Hidden",
    round: "Round {current} / {total}",
    seatLabel: "Your seat is {seat}",
    confirmVote: "Confirm your vote",
    choiceHint: "Choose a target, then confirm your action.",
    speechHint: "Your turn. Share your reasoning or pass.",
    busyHint: "Waiting for the next action…",
    endedHint: "This night has come to an end.",
    stoppedHint: "Game saved. Continue from History.",
    newGameHint: "Open settings to begin another night.",
    emptyHistory: "No games yet. Your first night awaits.",
    resume: "Resume",
    review: "Review",
    loading: "Loading…",
    checking: "Checking connection…",
    modelFound: "Connected. Found {count} models.",
    connection_failed: "Cannot connect. Check the URL, model, and API key.",
    stale_reply: "The game has moved on. Check the latest options.",
    game_active: "A game is in progress. Save and leave it first.",
    invalid_choice: "Please select a valid option.",
    game_not_found: "Game not found.",
    game_finished: "This game has finished.",
    resume_to_view: "Resume this unfinished game to keep hidden roles private.",
    networkError: "Connection failed. Please check your network and retry.",
    errorHelp:
      "Check connection settings. Saved games can be resumed from History.",
    winners: "Winners",
    ballots: "Votes",
    noOne: "None",
    rulesEmpty: "Start a game to see its complete rules here.",
    rulesBody: [
      [
        "01 · Receive a card",
        "You and four AI players each receive a role. With the standard rules, two extra cards remain face down in the center.",
      ],
      [
        "02 · Act at night",
        "Use your role’s ability to look at or exchange cards. What you learn at night is private.",
      ],
      [
        "03 · Discuss and vote",
        "Everyone speaks in seat order. Compare their stories and choose a player to vote for. You cannot vote for yourself.",
      ],
      [
        "04 · Reveal the truth",
        "The most voted players are eliminated, including ties. Nobody is eliminated if no one receives two votes. Morning roles decide the winners. Classic has additional rules including runoff votes.",
      ],
    ],
  },
};
const roles = {
  人狼: ["狼人", "Werewolf"],
  占い師: ["占卜师", "Seer"],
  怪盗: ["强盗", "Robber"],
  村人: ["村民", "Villager"],
  吊人: ["皮匠", "Tanner"],
  狩人: ["猎人", "Hunter"],
  下っ端: ["爪牙", "Minion"],
  いたずら者: ["捣蛋鬼", "Troublemaker"],
  酔っ払い: ["酒鬼", "Drunk"],
  不眠症者: ["失眠者", "Insomniac"],
  村長: ["村长", "Mayor"],
  独裁者: ["独裁者", "Dictator"],
  狂人: ["狂人", "Madman"],
  霊媒師: ["灵媒师", "Medium"],
};
let language = "ja";
try {
  const saved = localStorage.getItem("zinro-language");
  if (dictionaries[saved]) language = saved;
} catch {}
export const getLanguage = () => language;
export function setLanguage(value) {
  language = dictionaries[value] ? value : "ja";
  try {
    localStorage.setItem("zinro-language", language);
  } catch {}
  document.documentElement.lang = language;
}
export function t(key, params = {}) {
  let value = dictionaries[language][key] ?? dictionaries.ja[key] ?? key;
  if (typeof value !== "string") return value;
  for (const [k, v] of Object.entries(params))
    value = value.replaceAll(`{${k}}`, String(v));
  return value;
}
export function roleName(role) {
  return language === "ja"
    ? role
    : (roles[role]?.[language === "zh" ? 0 : 1] ?? role);
}
export function choiceName(value) {
  if (language === "ja") return value;
  let result = roleName(value);
  const known = {
    中央2枚: ["中央两张", "Both center cards"],
    交換しない: ["不交换", "Do not swap"],
    見ない: ["不查看", "Do not look"],
    なし: ["无", "None"],
    平和村: ["无人是狼人", "No werewolves"],
  };
  if (known[value]) return known[value][language === "zh" ? 0 : 1];
  return result.replace(/中央/g, language === "zh" ? "中央" : "Center ");
}
const roleHints = {
  占い師: [
    "他の 1 人のカード、または中央の 2 枚を見ることができます。",
    "你可以查看一名玩家的牌，或中央的两张牌。",
    "Look at another player’s card or both center cards.",
  ],
  怪盗: [
    "他の 1 人とカードを交換し、新しいカードを確認できます。",
    "可以与另一名玩家交换身份，并查看新牌。",
    "Swap with another player, then look at your new card.",
  ],
  人狼: [
    "仲間を確認します。正体を隠し、処刑を避けてください。",
    "确认同伴，隐藏身份，避免狼人出局。",
    "Find your fellow wolves. Conceal your identity and avoid elimination.",
  ],
  村人: [
    "夜の能力はありません。会話の矛盾から人狼を探しましょう。",
    "你没有夜间能力，请从发言矛盾中寻找狼人。",
    "You have no night ability. Find contradictions in the discussion.",
  ],
};
export function roleHint(role, fallback) {
  return roleHints[role]?.[{ ja: 0, zh: 1, en: 2 }[language]] ?? fallback;
}

// Translate deterministic engine text at the boundary; never translate player speech
// or change canonical choice values sent back to the engine. Unknown extension text
// remains readable in its original Japanese instead of receiving a guessed meaning.
const gameText = {
  "それでは夜になります。全員、目を閉じてください。": [
    "夜晚降临，请所有人闭上眼睛。",
    "Night falls. Everyone, close your eyes.",
  ],
  "朝になりました。全員、目を開けてください。": [
    "天亮了，请所有人睁开眼睛。",
    "Dawn has come. Everyone, open your eyes.",
  ],
  "それでは話し合いを始めてください。": [
    "现在开始讨论。",
    "You may begin the discussion.",
  ],
  "話し合いはここまでです。": ["讨论结束。", "The discussion is over."],
  "それでは投票です。指差す相手を決めてください。3、2、1、どうぞ。": [
    "现在开始投票，选择你的投票目标。三、二、一，请投票。",
    "Time to vote. Choose your target. Three, two, one, vote.",
  ],
  "それでは全員、カードを表にしてください。": [
    "现在，请所有人翻开身份牌。",
    "Everyone, reveal your cards.",
  ],
  "人狼は目を開けて、お互いを確認してください。": [
    "狼人睁眼，确认彼此。",
    "Werewolves, open your eyes and identify each other.",
  ],
  "人狼は目を開けて、お互いを確認してください。 人狼が 1 人だけなら、中央のカードを 1 枚見てもよいです。":
    [
      "狼人睁眼，确认彼此。如果只有一名狼人，可以查看一张中央牌。",
      "Werewolves, identify each other. A lone wolf may look at one center card.",
    ],
  "占い師は目を開けてください。他の 1 人のカードか、中央のカード 2 枚を見てください。":
    [
      "占卜师睁眼，查看另一名玩家的牌，或中央的两张牌。",
      "Seer, open your eyes. Look at another player’s card or both center cards.",
    ],
  "怪盗は目を開けてください。他の 1 人と自分のカードを交換し、新しいカードを見てください。":
    [
      "强盗睁眼，可与另一名玩家交换身份，并查看新牌。",
      "Robber, open your eyes. You may swap cards with another player and look at your new card.",
    ],
  "あなたは唯一の人狼です。中央のカードを 1 枚見ますか。": [
    "你是唯一的狼人，要查看一张中央牌吗？",
    "You are the lone werewolf. Would you like to look at a center card?",
  ],
  "誰のカードを見ますか。中央を 2 枚見ることもできます。": [
    "要查看谁的身份牌？也可以查看中央两张牌。",
    "Whose card will you look at? You may also look at both center cards.",
  ],
  "誰とカードを交換しますか。": [
    "要与谁交换身份牌？",
    "Whom will you swap cards with?",
  ],
  "どの 2 人のカードを入れ替えますか。": [
    "要交换哪两名玩家的牌？",
    "Which two players’ cards will you swap?",
  ],
  "中央のどのカードと交換しますか。": [
    "要与哪张中央牌交换？",
    "Which center card will you swap with?",
  ],
  "誰に投票しますか。": ["要投票给谁？", "Who will you vote for?"],
  人狼陣営の勝利: ["狼人阵营获胜", "The werewolf team wins"],
  村人陣営の勝利: ["村民阵营获胜", "The village team wins"],
  市民陣営の勝利: ["村民阵营获胜", "The village team wins"],
  吊人の勝利: ["皮匠获胜", "The Tanner wins"],
  吊人の単独勝利: ["皮匠独自获胜", "The Tanner wins alone"],
  下っ端の勝利: ["爪牙获胜", "The Minion wins"],
  全員敗北: ["所有人失败", "Everyone loses"],
  "誰も 2 票以上を得ませんでした。処刑はありません。": [
    "无人获得两票，无人出局。",
    "Nobody received two votes. No one is eliminated.",
  ],
  人狼陣営の勝ち: ["狼人阵营获胜", "The werewolf team wins"],
  村人陣営の勝ち: ["村民阵营获胜", "The village team wins"],
  "私は誰とも交換しなかった。私のカードは怪盗のまま。": [
    "我没有与任何人交换，身份仍是强盗。",
    "I did not swap with anyone. I am still the Robber.",
  ],
  "私は唯一の人狼だった。中央のカードは見なかった。": [
    "我是唯一的狼人，没有查看中央牌。",
    "I was the lone werewolf. I did not look at a center card.",
  ],
  "人狼は場にいない。中央にある。": [
    "玩家中没有狼人，狼人牌在中央。",
    "There are no werewolves among the players. The wolf cards are in the center.",
  ],
};
export function gameString(text) {
  if (language === "ja" || !text) return text;
  const index = language === "zh" ? 0 : 1;
  if (gameText[text]) return gameText[text][index];
  let m = text.match(/^([A-H])（あなた）は誰を指差しますか。$/);
  if (m)
    return language === "zh"
      ? `${m[1]}，你要投给谁？`
      : `${m[1]}, who will you vote for?`;
  m = text.match(/^(.+)（人狼）を処刑した。$/);
  if (m)
    return language === "zh"
      ? `狼人 ${m[1]} 已出局。`
      : `${m[1]} (Werewolf) was eliminated.`;
  m = text.match(/^(.+)は目を閉じてください。$/);
  if (m)
    return language === "zh"
      ? `${roleName(m[1])}请闭眼。`
      : `${roleName(m[1])}, close your eyes.`;
  m = text.match(/^私は ([A-H]) のカードを見た。「(.+)」だった。$/);
  if (m)
    return language === "zh"
      ? `我查看了 ${m[1]} 的牌，是「${roleName(m[2])}」。`
      : `I saw ${m[1]}'s card: ${roleName(m[2])}.`;
  m = text.match(
    /^私は (中央\d+) と (中央\d+) を見た。\1 は「(.+)」、\2 は「(.+)」だった。$/,
  );
  if (m)
    return `${choiceName(m[1])}: ${roleName(m[3])} · ${choiceName(m[2])}: ${roleName(m[4])}`;
  m = text.match(
    /^私は ([A-H]) とカードを交換した。私の新しいカードは「(.+)」だ。$/,
  );
  if (m)
    return language === "zh"
      ? `我与 ${m[1]} 交换了牌，新身份是「${roleName(m[2])}」。`
      : `I swapped cards with ${m[1]}. My new role is ${roleName(m[2])}.`;
  m = text.match(/^仲間の人狼は (.+) だ。$/);
  if (m)
    return language === "zh"
      ? `狼人同伴是 ${m[1]}。`
      : `My fellow werewolves: ${m[1]}.`;
  m = text.match(/^(\d+) 周目です。もう一度、順番に話してください。$/);
  if (m)
    return language === "zh"
      ? `第 ${m[1]} 轮讨论，请依次发言。`
      : `Round ${m[1]}. Please speak in seat order again.`;
  return text;
}
