"""Time the installed Muse model on the same short prompts as the local comparison."""
import argparse
import json
from time import perf_counter
from urllib.request import build_opener, ProxyHandler, Request

CASES = [
    ("warmup", "Reply with OK.", 32),
    ("math", "A shop has 17 boxes with 24 pencils each. It sells 39 pencils. Reply with just the number left.", 160),
    ("chat", "Explain why the seasons change to a curious child in exactly three short paragraphs. Include an example from Australia.", 320),
    ("code", "Return only Python code implementing a generic LRU cache using OrderedDict. Include get and put and a small test. No prose.", 384),
    ("chat2", "Explain how a bicycle stays upright in 200 words using simple language.", 320),
    ("code2", "Write a Python function that merges overlapping closed intervals and include five unit tests. Return just the code.", 384),
    ("retrieval", "Read the records and give only the value for record 371.\n"
     + "".join(f"Record {i}: {i*37%991}\n" for i in range(500))
     + "What is the value for record 371?", 512),
    ("python", "Write a Python is_prime(n) function using trial division. Respond with only the function, no prose.", 1024),
]


def measure(name, prompt, limit, model="muse15"):
    payload = dict(model=model, messages=[dict(role="user", content=prompt)],
                   temperature=0, max_tokens=limit,
                   stream=True, stream_options={"include_usage": True})
    if model == "muse15":
        payload["reasoning_effort"] = "low"
    request = Request("http://127.0.0.1:18893/v1/chat/completions",
                      json.dumps(payload).encode(), {"Content-Type": "application/json"})
    opener = build_opener(ProxyHandler({}))
    first = finish = tokens = None
    done = False
    output = []
    start = perf_counter()
    with opener.open(request, timeout=360) as response:
        for line in response:
            if line.startswith(b"data:") and line[5:].strip() == b"[DONE]":
                done = True
                break
            if not line.startswith(b"data:"):
                continue
            event = json.loads(line[5:])
            if "error" in event:
                raise RuntimeError(event["error"])
            if event.get("usage"):
                tokens = event["usage"]["completion_tokens"]
            for choice in event.get("choices", []):
                delta = choice.get("delta") or {}
                if first is None and any(delta.get(k) for k in ("content", "reasoning_content", "reasoning")):
                    first = perf_counter()
                output.append(delta.get("content") or "")
                finish = choice.get("finish_reason") or finish
    end = perf_counter()
    if not done or first is None or not tokens or finish not in ("stop", "length"):
        raise RuntimeError(f"Incomplete stream for {name}")
    return dict(name=name, tokens=tokens, seconds=end-start, ttft=first-start,
                tps=(tokens-1)/(end-first), finish=finish, output="".join(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--long", action="store_true", help="Allow 1536 tokens per timed prompt")
    args = parser.parse_args()
    results = []
    for name, prompt, limit in CASES:
        row = measure(name, prompt, 1536 if args.long and name != "warmup" else limit)
        print(json.dumps(row), flush=True)
        if name != "warmup":
            results.append(row)
    total = sum(r["seconds"] for r in results)
    decode = total - sum(r["ttft"] for r in results)
    print(json.dumps(dict(name="total", seconds=total,
                          tps=sum(r["tokens"]-1 for r in results)/decode,
                          truncated=[r["name"] for r in results if r["finish"] == "length"])))


if __name__ == "__main__":
    main()
