"""Run from the directory containing gemma."""

import argparse
import json
import re
import time
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from .dialogue.dialogue import Dialogue
from .dialogue.guide import Guide
from .dialogue.prompts import (
    GENERAL,
    IDENTITY,
    dialogue_request,
    needs_local_evidence,
    request_kind,
)
from .inference.server import session
from .inference.stream import answer
from .integration.audio import check, connect
from .integration.world_link import load_scene, route, world_link
from .vision.observe import observe
from .voice.wake import WakeListener
from .voice.fall import FallResponse


def voice(infer, image=None, target="사람"):
    dialogue = Dialogue()
    guide = Guide()
    intro = 0
    infer.system = GENERAL
    infer("한국어로 인사하세요.", (), None, 8)
    with connect() as exchange, world_link() if image else nullcontext() as rpc:
        if rpc:
            print("저장 장면", load_scene(rpc, infer, image, target)["accepted"])
        listener = WakeListener()
        fall = FallResponse()
        print("대기 중 · 모비야로 시작 · 대화 중 그만 또는 Ctrl+C로 종료", flush=True)
        while True:
            packet = listener.listen(exchange)
            if packet is None:
                if not listener.active or listener.cue:
                    fall.pending = False
                continue
            q = packet["text"]
            if q.strip(" .?!") in ("그만", "종료", "테스트 종료", "멈춰"):
                return
            if fall.handle(q, exchange):
                dialogue.clear(guide)
                continue
            if rpc:
                packet = route(rpc, q, exchange)
                if "playback" in packet:
                    dialogue.clear(guide)
                    print(json.dumps(packet, ensure_ascii=False))
                    continue
            h = dialogue.prepare(q, guide)
            infer.system, prompt, h = dialogue_request(q, h, intro_index=intro)
            if infer.system == IDENTITY and not re.search(r"모델|이름\s*만", q):
                intro += 1
            guide.previous = not needs_local_evidence(q) and guide.eligible(
                q, request_kind(q)
            )
            if guide.previous:
                gen = guide.generate(q, infer)
                tail = gen.get("invitation")
                if tail:
                    exchange(op="lead", text=gen["text"].removesuffix(tail).strip())
                    play = exchange(op="tail", text=tail)
                else:
                    play = exchange(op="say", text=gen["text"])
            else:
                gen, play = answer(infer.port, prompt, exchange, infer.system, h)
            print("질문", q, "답변", gen["text"])
            if not dialogue.commit(q, gen, play):
                guide.previous = False
                print("재생 또는 응답 종료 상태를 확인하세요.")
                if play.get("exit", 0) != 0:
                    raise RuntimeError("Orin playback failed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["voice", "check", "eval", "image", "replay"])
    parser.add_argument("--image", type=Path)
    parser.add_argument("--target", default="사람")
    parser.add_argument("--question", action="append")
    args = parser.parse_args()
    if args.image and (
        not args.image.is_file()
        or args.image.suffix.lower() not in (".jpg", ".jpeg", ".png")
    ):
        parser.error("Supply a saved JPEG or PNG")
    if args.mode == "replay" and (not args.image or not args.question):
        parser.error("replay requires --image and --question")
    if args.mode in ("voice", "check"):
        check()
        if args.mode == "check":
            return
    if args.mode == "image" and not args.image:
        parser.error("Supply --image with a saved JPEG or PNG")
    with session() as infer:
        if args.mode == "voice":
            voice(infer, args.image, args.target)
        elif args.mode == "replay":
            with world_link() as rpc:
                print(
                    json.dumps(
                        load_scene(rpc, infer, args.image, args.target),
                        ensure_ascii=False,
                    )
                )
                for q in args.question:
                    print(
                        json.dumps(
                            dict(question=q, packet=rpc("query", text=q)),
                            ensure_ascii=False,
                        )
                    )
        elif args.mode == "image":
            started = time.monotonic()
            _, obs = observe(
                infer,
                args.target,
                [str(args.image)],
                ["무엇을 하고 있어?", "어디에 있어?", "자세가 어때?"],
            )
            print(
                json.dumps(
                    dict(
                        target=args.target,
                        model_observation=obs,
                        elapsed=time.monotonic() - started,
                    ),
                    ensure_ascii=False,
                )
            )
        else:
            from .experiments.dialogue_eval import execute

            folder = Path("gemma/runs") / datetime.now().strftime(
                "dialogue-%Y%m%d-%H%M%S-%f"
            )
            folder.mkdir(parents=True)

            def save(name, data):
                (folder / name).write_text(
                    json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8"
                )

            print(folder)
            execute(infer, save)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n모비를 종료합니다.")
