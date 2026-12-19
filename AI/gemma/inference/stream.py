"""Single generation. Only split after a complete sentence, preserving decimals."""

import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor


def boundary(text):
    match = re.search(r'(?<=[가-힣a-zA-Z0-9])[.!?。？！][”’"]?(?=\s+\S)', text)
    return match.end() if match else 0


def answer(port, q, exchange, system=None, history=()):
    opts = dict(
        temperature=0,
        max_tokens=120,
        cache_prompt=False,
        chat_template_kwargs=dict(enable_thinking=False),
        stream=True,
        stream_options=dict(include_usage=True),
    )
    payload = dict(
        **opts,
        messages=[*history, dict(role="user", content=[dict(type="text", text=q)])],
    )
    if system:
        payload["messages"].insert(0, dict(role="system", content=system))
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        json.dumps(payload).encode(),
        {"Content-Type": "application/json"},
    )
    t = time.monotonic()
    raw = []
    text = ""
    cut = 0
    job = None
    reason = None
    first = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            req, timeout=60
        ) as res:
            for line in res:
                if not line.startswith(b"data: ") or b"[DONE]" in line:
                    continue
                chunk = json.loads(line[6:])
                raw.append(chunk)
                for choice in chunk.get("choices", []):
                    text += choice.get("delta", {}).get("content") or ""
                    reason = choice.get("finish_reason") or reason
                    if not job:
                        cut = boundary(text)
                        if cut:
                            first = time.monotonic() - t
                            job = pool.submit(
                                exchange, op="lead", text=text[:cut].strip()
                            )
        elapsed = time.monotonic() - t
        result = dict(
            prompt=q,
            opts=opts,
            raw=raw,
            text=text.strip(),
            s=elapsed,
            first_sentence_s=first,
            finish=reason,
        )
        if job:
            result["lead"] = job.result()
            if result["lead"].get("error"):
                return result, result["lead"]
            play = exchange(
                op="tail", text=text[cut:].strip() if reason == "stop" else ""
            )
        elif text.strip() and reason == "stop":
            play = exchange(op="say", text=text.strip())
        else:
            play = dict(skipped=True)
        return result, play
