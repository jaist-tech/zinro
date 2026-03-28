#!/usr/bin/env bash
# make_role_dirs_v2.sh
# 7役職から4人を選ぶ全組み合わせ（35通り）のディレクトリと空ファイルを作成
# 使い方: bash make_role_dirs_v2.sh [出力ルート名]
set -u

OUT_ROOT="${1:-combos_4}"

# 役職（順序は固定）
roles=(人狼 狂人 占い 吊人 独裁 狩人 村人)

mkdir -p -- "$OUT_ROOT"

N=${#roles[@]}
count=0

for ((a=0; a<N-3; a++)); do
  for ((b=a+1; b<N-2; b++)); do
    for ((c=b+1; c<N-1; c++)); do
      for ((d=c+1; d<N; d++)); do
        combo_name="${roles[a]}_${roles[b]}_${roles[c]}_${roles[d]}"
        combo_dir="$OUT_ROOT/$combo_name"
        mkdir -p -- "$combo_dir" || continue

        # 各役職の「立ち回り」用の空ファイル（上書きで空にするなら : > を使用）
        : > "$combo_dir/${roles[a]}.md"
        : > "$combo_dir/${roles[b]}.md"
        : > "$combo_dir/${roles[c]}.md"
        : > "$combo_dir/${roles[d]}.md"

        # 組み合わせのメモ
        if [[ ! -e "$combo_dir/README.md" ]]; then
          printf "# 組み合わせ\n\n- %s\n- %s\n- %s\n- %s\n\n（各 *.md に立ち回りを記述）\n" \
            "${roles[a]}" "${roles[b]}" "${roles[c]}" "${roles[d]}" > "$combo_dir/README.md"
        fi

        ((count++))
      done
    done
  done
done

echo "作成完了: $count 通り ($OUT_ROOT に出力)"
