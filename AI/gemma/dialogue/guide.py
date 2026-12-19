"""Rotate conversation starters using only prior generated examples."""

import re
from difflib import SequenceMatcher

TOPICS = [
    ("남은 재료로 요리법 제안", "재료|요리|냉장고|메뉴|반찬|음식"),
    ("심심할 때 가볍게 나눌 대화 주제 제안", "대화|이야기|말동무|심심"),
    ("쉬운 동물 퀴즈 한 문제 내기", "동물|퀴즈|수수께끼"),
    ("어려운 낱말을 쉽게 설명하기", "낱말|단어|뜻|용어"),
    ("간단한 숫자 계산 돕기", "계산|더하|합계|얼마"),
    ("말해 준 단어 끝 글자로 시작하는 낱말 찾기", "글자|단어|낱말|끝말잇기"),
    ("집에서 할 수 있는 취미 추천", "집에서|취미|실내"),
    ("한국어 문장을 영어로 번역하기", "영어|번역"),
    ("친구에게 전할 감사 인사 문구 제안", "감사|고마|인사"),
    ("생일 선물 아이디어 내기", "선물|생일"),
    ("여행 준비물 추천", "여행|짐|준비물"),
    ("짧은 동화 들려주기", "동화|이야기"),
]
UNAVAILABLE = re.compile(
    r"기사|파일|문서|요약|웹검색|실시간|날씨|카메라|사진|영상|예약|알람|전화걸|보내드|전송|재생|주행|조종|배달|주문해"
)


def compact(text):
    return re.sub(r"[^가-힣a-zA-Z0-9]", "", text)


def fragments(text):
    parts = [compact(s) for s in re.split(r'[.!?。？！\n“”"]+', text)]
    return [
        s
        for s in parts
        if len(s) >= 5 and not s.startswith(("처럼말씀", "처럼물어", "예를들어"))
    ]


class Guide:
    def __init__(self):
        self.used = set()
        self.phrases = []
        self.previous = False
        self.openings = 0
        self.last_was_opening = False

    def resume(self, plays):
        for path in plays:
            import json

            g = json.loads(path.read_text("utf8")).get("generation", {})
            if g.get("route") == "conversation_starter":
                self.openings += 1
                if g.get("example"):
                    self.phrases.append(compact(g["example"]))
        self.phrases = self.phrases[-10:]

    def eligible(self, q, kind):
        t = compact(q)
        # Only bare question-seeking utterances, not advice about asking another person.
        if re.fullmatch(
            r"(질문(을)?해|물어봐)야(할까|될까|하나|하지|되나|되지)(요)?", t
        ):
            return True
        if self.previous and re.fullmatch(
            r"(다른(거|건|예시|것도)|또(뭐|뭐가|어떤거|다른거)?)(도|는)?(있어|알려줘|말해줘|없어|보여줘)?",
            t,
        ):
            return True
        if re.search(
            r"면접|친구|엄마|선생님|상사|의사|연습용|대화연습|영어로|번역|뜻이|라고했|한문장|두개|세개|[0-9]개|사진|영상|날씨|대해|관련|방금|아까|했지|했어|했는지|시험|병원|과제",
            t,
        ):
            return False
        return kind in ("examples", "capabilities") or bool(
            re.search(r"(질문|물어|대화|무슨말|할말).*(모르겠|몰라|안떠올|막막)", t)
        )

    def opening(self, q, infer):
        themes = (
            "기분 전환",
            "처음 해볼 취미",
            "좋아하는 음악",
            "즐거웠던 기억",
            "쉬는 시간",
            "산책",
            "어릴 적 추억",
            "요즘의 관심사",
            "좋아하는 계절",
            "하루 일과",
        )
        theme = themes[self.openings % len(themes)]
        self.openings += 1
        invitations = (
            "지금은 어떤 이야기가 하고 싶으세요?",
            "요즘 새로 해 보고 싶은 게 있으세요?",
            "평소 어떤 음악을 좋아하세요?",
            "문득 떠오르는 좋은 기억이 있으세요?",
            "쉬실 때 주로 뭘 하세요?",
            "어떤 길을 걷는 걸 좋아하세요?",
            "어릴 때는 무슨 놀이를 좋아하셨어요?",
            "최근에 관심이 생긴 게 있으세요?",
            "어느 계절에 가장 기분이 좋으세요?",
            "오늘 하루는 어떠셨어요?",
        )
        starts = (
            "질문이 바로 안 떠올라도 괜찮아요.",
            "그럼 제가 먼저 여쭤볼게요.",
            "꼭 질문으로 시작할 필요는 없어요.",
            "가볍게 이야기부터 나눠 봐요.",
            "생각나는 대로 편하게 말씀해 주세요.",
        )
        lead = starts[(self.openings - 1) % len(starts)]
        prompt = (
            "대화 상대가 무슨 말을 할지 고민하고 있어요. 상대에게 "
            + theme
            + "에 관해 직접 건넬 "
            "부담 없는 질문 하나만 짧은 존댓말로 쓰세요. 따옴표, 설명, 인사 없이 물음표로 끝내세요."
        )
        rejected = []
        for attempt in range(2):
            r = infer(prompt, (), None, 40)
            question = r["text"].strip(' “”"')
            key = compact(question)
            if (
                re.fullmatch(r'[^.!?“”"\n]+(요|까요)\?', question)
                and len(key) >= 5
                and not UNAVAILABLE.search(key)
                and not re.search("모비|당신|너는|예를들면", key)
                and not any(
                    SequenceMatcher(None, key, p).ratio() >= 0.78 for p in self.phrases
                )
            ):
                source = "gemma_question_with_dialogue"
                break
            rejected.append(r)
            prompt += " 다른 표현으로 일상적인 질문 한 문장만 쓰세요."
        else:
            question = invitations[(self.openings - 1) % len(invitations)]
            source = "dialogue_only"
        self.phrases.append(compact(question))
        return dict(
            r,
            original_text=r["text"],
            text=lead + " " + question,
            topic=theme,
            route="conversation_starter",
            source=source,
            rejected=rejected,
            example=question,
            invitation=question,
        )

    def generate(self, q, infer):
        t = compact(q)
        follow = self.last_was_opening and t.startswith(("다른", "또", "물어봐야"))
        self.last_was_opening = follow or bool(
            re.search("질문|물어|할말|무슨말|대화.*(모르겠|막막)", t)
        )
        if self.last_was_opening:
            return self.opening(q, infer)
        trials = []
        for i, (topic, pattern) in enumerate(TOPICS):
            if i in self.used:
                continue
            self.used.add(i)
            prompt = (
                "당신은 모비입니다. 사용자는 모비에게 무엇을 물어볼 수 있는지 궁금해합니다. "
                "이번에 소개할 기능은 "
                + topic
                + "입니다. 이 기능으로 무엇을 도울 수 있는지 자연스러운 존댓말로 짧게 소개하고 "
                "사용자가 실제로 말할 만한 구체적인 질문 예시 하나를 따옴표 안에 넣어 주세요. "
                "예시에는 요청하는 작업과 대상을 모두 명시하세요. 예시에 답하지 마세요. 인사와 자기소개는 생략하세요.\n질문: "
                + q
            )
            r = infer(prompt, (), None, 96)
            text = r["text"]
            parts = fragments(text)
            examples = re.findall(r'["“]([^"”]+)["”]', text)
            if "번역" in topic and not any(
                re.search(r"영어|번역", s) for s in examples
            ):
                trials.append(r)
                if len(trials) == 2:
                    break
                continue
            duplicate = any(
                SequenceMatcher(None, a, b).ratio() >= 0.82 or a[:9] == b[:9]
                for a in parts
                for b in self.phrases
            )
            accepted = bool(
                parts
                and not duplicate
                and not UNAVAILABLE.search(compact(text))
                and re.search(pattern, text)
                and ("?" in text or "“" in text or '"' in text)
                and r["raw"]["choices"][0]["finish_reason"] == "stop"
            )
            if accepted:
                self.phrases.extend(parts)
                return dict(r, topic=topic, rejected=trials)
            trials.append(r)
            if len(trials) == 2:
                break
        # No duplicate fallback or invented capability. Ask for a topic instead.
        r = infer(
            "사용자에게 관심 있는 주제나 취미를 물어보는 짧은 존댓말 질문만 작성하세요. 예시는 생략하세요. 사용자 발화: "
            + q,
            (),
            None,
            48,
        )
        return dict(r, topic=None, rejected=trials)
