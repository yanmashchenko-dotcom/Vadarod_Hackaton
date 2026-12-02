"""Нечёткий поиск контрагентов (похожие названия, опечатки, ООО/ИП/кавычки)."""
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

LEGAL_FORMS = r"\b(ооо|оао|зао|одо|чуп|уп|ип|чтуп|ао)\b"


def normalize(name: str) -> str:
    s = name.lower().replace("ё", "е")
    s = re.sub(r"[«»\"'“”„]", " ", s)
    s = re.sub(LEGAL_FORMS, " ", s)
    s = re.sub(r"[-–—_.,]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r" банка$", " банк", s)


def similarity(query: str, name: str) -> float:
    q, n = normalize(query), normalize(name)
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    ratio = SequenceMatcher(None, q, n).ratio()
    # Запрос целиком входит в название как отдельные слова: «ромашка» ⊂ «ромашка плюс»
    q_tokens, n_tokens = set(q.split()), set(n.split())
    if q_tokens and q_tokens <= n_tokens:
        ratio = max(ratio, 0.6 + 0.35 * len(q_tokens) / len(n_tokens))
    return round(ratio, 3)


@dataclass
class Match:
    id: int
    name: str
    score: float


@dataclass
class SearchResult:
    matches: list[Match]
    exact: bool
    ambiguous: bool
    note: str


def search(query: str, candidates: list[tuple[int, str]], min_score: float = 0.5) -> SearchResult:
    scored = sorted(
        (Match(cid, name, similarity(query, name)) for cid, name in candidates),
        key=lambda m: m.score,
        reverse=True,
    )
    matches = [m for m in scored if m.score >= min_score][:5]
    if not matches:
        return SearchResult([], False, False, f"Контрагент «{query}» не найден среди известных получателей.")
    top = matches[0]
    exact = top.score == 1.0
    close = [m for m in matches[1:] if top.score - m.score < 0.12]
    if exact:
        others = [m.name for m in matches[1:] if m.score >= 0.7]
        note = "Найдено точное совпадение."
        if others:
            note += f" Внимание: есть похожие контрагенты — {', '.join(others)}. Уточните у пользователя, если есть сомнения."
        return SearchResult(matches, True, False, note)
    if close:
        names = ", ".join(m.name for m in [top, *close])
        return SearchResult(matches, False, True, f"Несколько похожих контрагентов: {names}. Нужно уточнить у пользователя.")
    return SearchResult(matches, False, False, f"Наиболее похожий контрагент: {top.name} (не точное совпадение — подтвердите).")
