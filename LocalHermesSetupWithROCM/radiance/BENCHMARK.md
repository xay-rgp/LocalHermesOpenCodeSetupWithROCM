# Muse Glimmer 1.5 30B on RX 9060 XT 16 GB

Measured on December 30, 2026 with Radiance 2.14.0, ROCm 10.2, a 65,536-token context, i8 KV cache and seven DFlash2 draft tokens. The comparison uses earlier runs on the same machine. Different weights, quantization and runtime settings mean the results compare complete setups.

| Streaming tokens per second | Abliterated IQ3S GPTQ | Previous IQ3R QAD | llama.cpp Q3_K_M |
|---|---:|---:|---:|
| All seven prompts, pooled | 78.4 | 72.7 | 42.6 |
| LRU cache | 139.5 | 120.0 | 57.2 |
| Seasons explanation | 55.0 | 51.9 | 33.5 |
| Primality function | 156.2 | 103.7 | 60.2 |

Individual rows show the mean of two passes. The pooled rate divides the sum of completion tokens after each first token by total time from first streamed text or reasoning to stream end. It includes reasoning tokens. Streaming chunks can inflate short-response estimates. Warmup is excluded.

The abliterated build took 24.10 and 21.54 seconds for the seven prompts, including prompt handling. The first lookup over 500 records took 2.45 seconds to start streaming. The repeat took 0.13 seconds with prefix caching. The service reported 12.82 GiB held on the GPU at load.

The bicycle explanation and interval-merging task reached the original token limits on both passes with all three setups. A separate 1,536-token pass on the abliterated build completed all seven prompts in 28.53 seconds. The new model answered arithmetic and lookup correctly. Its cache implementation passed update and eviction checks, its primality function passed inputs from -5 through 1,000, and the complete interval code passed its five generated tests.

## Repeat the benchmark

With the service active and no other requests running, run these commands from the setup directory.

```bash
python radiance/benchmark.py
python radiance/benchmark.py
python radiance/benchmark.py --long
```

The script sends fixed text prompts to localhost at temperature zero and low reasoning effort. It prints JSON lines including generated answers and timings. It does not execute generated code. Normal OpenCode sessions may use different sampling, tool prompts and output lengths.

## Qwen4 on Radiance

With clients closed and the Qwen preset installed, restart the service for a cold model and run the Rust benchmark.

```bash
systemctl --user restart radiance-muse && python radiance/benchmark_qwen.py --wait
```

The first request includes model loading after a restart. Three prompts vary near the start and three follow-ups reuse the last module. Cache hits depend on the server. The benchmark divides reported completion tokens (including reasoning) by total wall time for end_to_end_tps. The streaming estimate excludes the first delta latency and assumes one token in that delta. Batched delivery can inflate it. These measurements cover the local API and exclude OpenCode tools and UI overhead.
