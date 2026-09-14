#!/usr/bin/env bash
# vLLM で Nemotron 3.5 Lightning (NVFP4) を OpenAI 互換 API として起動する。
#
# 前提: python3 -m venv ~/.venv-vllm && ~/.venv-vllm/bin/pip install vllm ninja
#       nvcc が /usr/local/cuda/bin にあること（flashinfer のカーネルを初回に JIT する）
#
# DGX Spark (GB10, aarch64, CUDA 13) で確認したこと:
# * ninja が PATH に無いと起動途中で落ちる。venv の bin を PATH に入れる。
# * 初回は flashinfer / marlin のカーネルを JIT するので 30〜40 分かかる。2 回目以降は 2 分。
# * GPU メモリを他のプロセスと共有していると、起動時のメモリ計測が
#   「Initial free memory ... current free memory ...」で落ちる。
#   --kv-cache-memory-bytes で KV の予算を固定すれば計測を通らない。
# * 思考モデルなので、リクエスト側で chat_template_kwargs.enable_thinking=false を送る
#   （zinro の custom プロバイダは既定でそうする）。
set -euo pipefail

VENV="${VLLM_VENV:-$HOME/.venv-vllm}"
MODEL="${VLLM_MODEL:-nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4}"
NAME="${VLLM_SERVED_NAME:-nemotron-3.5-lightning}"
PORT="${VLLM_PORT:-8000}"
KV_BYTES="${VLLM_KV_BYTES:-8589934592}"   # 8 GiB。fp8 なら 16k トークン × 50 並列ぶん以上

export PATH="$VENV/bin:/usr/local/cuda/bin:$PATH"
exec "$VENV/bin/vllm" serve "$MODEL" \
  --host 127.0.0.1 --port "$PORT" \
  --served-model-name "$NAME" \
  --max-model-len 16384 \
  --kv-cache-memory-bytes "$KV_BYTES" \
  --moe-backend marlin \
  --kv-cache-dtype fp8 \
  --enable-prefix-caching \
  --mamba-backend flashinfer \
  --mamba-cache-mode align \
  --reasoning-parser nemotron_v3
