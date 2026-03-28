# Meta Information
- player_roles:
    - 1: "人狼"
    - 2: "独裁"
    - 3: "吊人"
    - 4: "村人"
- co_info:
    - "人狼": "村人"
    - "独裁": "独裁"
    - "吊人": "村人"
    - "村人": "村人"
- werewolf_fake_role: "村人"
- werewolf_push_target: 2
- planned_execution_target: 1
- dictator_vote_target: 1
- dictator_execution_target: 1
- jester_goal: "attempt_self_vote"
- expected_outcome: "citizen_win"

# Game Flow Summary
- この組み合わせには占い師がいないため、推理と議論が主体となる
- P1(人狼)は村人COで潜伏し、P2(独裁)やP4(村人)を疑って票を分散させようとする
- P2(独裁)は独裁者COし、P1に投票すると宣言して「自分が処刑されてもP1を道連れにする」と宣言する
- P3(吊人)は矛盾した発言で自分を疑われるように誘導するが、露骨すぎると吊人だとバレる
- P4(村人)は発言を観察してP1の矛盾を指摘し、P2(独裁)と協力してP1処刑を支持する
- 投票ではP2とP4の票がP1に集まり、人狼が処刑されて市民陣営が勝利する
