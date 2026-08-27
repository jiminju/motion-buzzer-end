import re
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from enum import Enum

try:
    from rapidfuzz import fuzz
except ImportError:
    fuzz = None


class Verdict(str, Enum):
    CORRECT = "CORRECT"
    REVIEW = "REVIEW"
    INCORRECT = "INCORRECT"


@dataclass(frozen=True)
class JudgeResult:
    verdict: Verdict
    reason: str
    score: float
    normalized_input: str

    def to_dict(self):
        data = asdict(self)
        data["verdict"] = self.verdict.value
        return data


PATTERNS = [
    r"^음+",
    r"^어+",
    r"정답은?",
    r"제\s*생각에는",
    r"아마",
    r"입니다",
    r"이에요",
    r"예요",
]


def normalize_answer(text):
    value = text.lower().strip()
    for pattern in PATTERNS:
        value = re.sub(pattern, "", value)
    return re.sub(r"[^가-힣a-z0-9]", "", value)


def similarity(a, b):
    if fuzz:
        return float(fuzz.ratio(a, b))
    return SequenceMatcher(None, a, b).ratio() * 100


def judge_answer(spoken_text, accepted_answers, correct_threshold=85, review_threshold=70):
    entered = normalize_answer(spoken_text)
    answers = [normalize_answer(x) for x in accepted_answers if normalize_answer(x)]

    if not entered:
        return JudgeResult(Verdict.INCORRECT, "EMPTY", 0, entered)
    if not answers:
        raise ValueError("허용 답안이 필요합니다.")
    if entered in answers:
        return JudgeResult(Verdict.CORRECT, "EXACT_MATCH", 100, entered)
    if any(len(a) >= 2 and a in entered for a in answers):
        return JudgeResult(Verdict.CORRECT, "ANSWER_CONTAINED", 100, entered)

    score = max(similarity(entered, a) for a in answers)
    if score >= correct_threshold:
        verdict = Verdict.CORRECT
    elif score >= review_threshold:
        verdict = Verdict.REVIEW
    else:
        verdict = Verdict.INCORRECT

    return JudgeResult(verdict, "FUZZY_MATCH", round(score, 2), entered)
