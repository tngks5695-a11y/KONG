"""편람 공통 파일의 '단과대학(학과)별 졸업소요학점 구성표'를 JSON으로 뽑는다(개발용, 한 번만 실행).

사용: python -I extract_requirements.py <공통 pdf> <학과 목록 txt> <출력 json> [첫쪽 끝쪽]

- 표마다 위쪽에 있는 '※ YYYY학년도 입학자부터 적용'과 '○ 단과대학'을 찾아 붙인다(없으면 앞 쪽에서 이어짐).
- 머리글은 병합 칸을 위 칸 범위 안에서만 옆으로 채워 '교양/기초교양/필수' 같은 경로를 만들고 표준 키로 바꾼다.
- 값: "8" → [8, 8], "12～" → [12, None], "1～11" → [1, 11], "-"/빈칸 → None.
  한 칸에 값이 두 개("8 8", "- 22～")면 교직과정 변형 줄로 나눈다. 줄바꿈으로 갈라진 "69～9 3"은 69～93으로 붙인다.
- 줄마다 합계를 검산해 맞지 않으면 check에 이유를 남긴다.
"""
from __future__ import annotations

import difflib
import json
import re
import sys
from pathlib import Path

import pdfplumber

pdf_path, list_path, out_path = sys.argv[1:4]
first, last = (int(sys.argv[4]), int(sys.argv[5])) if len(sys.argv) > 5 else (22, 100)

KNOWN = []
for line in Path(list_path).read_text(encoding="utf-8-sig").splitlines():
    m = re.match(r"\s+\d+_(.+?) \(p\d+-\d+\)\.pdf", line)
    if m and "교육목표" not in m.group(1):
        KNOWN.append(m.group(1))
KNOWN_NORM = {re.sub(r"[\s()·・]", "", k): k for k in KNOWN}

YEAR = re.compile(r"(\d{4})학년도\s*입학자\S*\s*적용")
COLLEGE = re.compile(r"○\s*(\S+(?:대학|학부|학과))")


TILDES = str.maketrans({"～": "~", "∼": "~", "〜": "~", "–": "-"})


def clean(text: str | None) -> str:
    """공백을 모두 빼고 여러 물결표(～∼〜)를 '~'로, 줄표(–)를 '-'로 맞춘다."""
    return re.sub(r"\s+", "", (text or "").translate(TILDES))


def key_for(path: list[str]) -> str | None:
    """머리글 경로(위 칸 → 아래 칸)를 표준 키('기초교양필수', '전공계', '졸업' 등)로 바꾼다. 모르는 경로는 None."""
    s = "/".join(path)
    if not path:
        return None
    if path[0].startswith("학과") or path[0].startswith("(전공)"):
        return "name"
    if path[0] == "구분":
        return "variant"
    if "졸업" in s:
        return "졸업"
    if "교직" in s:
        return "교직"
    if "일반선택" in s or "융합탐색" in s:
        return "일반선택"
    if "공유대학" in s or "DSC" in s or "연계전공" in s:
        return "공유대학"
    if path[0] == "교양":
        if "기초교양" in s:
            return "기초교양필수" if s.endswith("필수") else "기초교양선택"
        if "균형교양" in s:
            return "균형교양"
        if "소양교양" in s:
            return "소양교양필수" if s.endswith("필수") else "소양교양선택"
        for old, new in (("공통기초", "공통기초교양"), ("학문기초", "학문기초교양"), ("핵심", "핵심교양"), ("일반", "일반교양")):
            if path[-1].startswith(old):
                return new
        if path[-1] == "계":
            return "교양계"
    if path[0] == "전공":
        if "심화" in s:
            return "전공심화"
        if "최소전공인정학점" in s:
            tail = path[-1]
            if tail == "소계":
                return "최소전공인정"
            mapping = {"전공필수": "전공필수", "전공선택": "전공선택", "전공기초": "전공기초", "콜라주": "콜라주",
                       "전공핵심": "전공핵심", "기초": "전공기초", "필수": "전공필수", "선택": "전공선택"}
            return mapping.get(tail)
        if path[-1] == "계":
            return "전공계"
    return None


def header_keys(rows: list[list[str | None]]) -> tuple[list[str | None], list[list[str]]]:
    """머리글 줄들로 열마다 경로를 만들고(병합 칸은 위 칸 범위 안에서만 옆으로 채움) 열별 표준 키와 경로를 돌려준다."""
    ncols = len(rows[0])
    paths = [[] for _ in range(ncols)]
    for row in rows:
        filled = []
        for c in range(ncols):
            value = clean(row[c])
            if not value and c > 0 and filled[c - 1] and paths[c - 1] == paths[c]:
                value = filled[c - 1]
            filled.append(value)
        for c in range(ncols):
            if filled[c] and (not paths[c] or paths[c][-1] != filled[c]):
                paths[c].append(filled[c])
    return [key_for(p) for p in paths], paths


VALUE = re.compile(r"^(\d+)?(~)?(\d+)?$")


def parse_value(token: str) -> list[int | None] | None:
    """'8' → [8, 8], '12~' → [12, None], '1~11' → [1, 11]. '-'·빈칸·숫자 없는 글자는 None, 읽을 수 없으면 ValueError."""
    if token in ("", "-"):
        return None
    token = re.sub(r"(?<=\d)-(?=\d)", "~", token)  # "1-31" → "1~31"
    lead = re.match(r"^(\d+)\(", token)  # "18(기초교양필수8,…포함)", "50(복수전공)"
    if lead:
        token = lead.group(1)
    if not re.search(r"\d", token):  # "연계", "학과별전공선택자와동일"
        return None
    m = VALUE.match(token)
    if not m or (m.group(1) is None and m.group(3) is None):
        raise ValueError(token)
    low = int(m.group(1)) if m.group(1) else 0
    high = int(m.group(3)) if m.group(3) else (None if m.group(2) else low)
    if high is not None and high < low:
        raise ValueError(token)
    return [low, high]


def parse_cell(text: str | None) -> tuple[list[list[int | None] | None], str]:
    """칸 → 값 목록(교직 변형이면 2개)."""
    raw = (text or "").translate(TILDES).strip()
    paren = re.fullmatch(r"(.+?)\((.+)\)", clean(raw))
    if paren and re.fullmatch(r"[\d~]+", paren.group(2)):  # "75~(36~)", "120(60)": 괄호 안은 편입생 값
        return [parse_value(paren.group(1)), parse_value(paren.group(2))], "편입"
    if paren:  # "18(기초교양필수8,소양교양필수2포함)": 앞 숫자만
        return [parse_value(paren.group(1))], ""
    tokens = raw.split()
    if len(tokens) <= 1:
        return [parse_value(clean(raw))], ""
    if len(tokens) == 2:
        merged = tokens[0] + tokens[1]
        try:
            single = parse_value(merged)
        except ValueError:
            single = None
        joinable = tokens[0].endswith("~") or (re.fullmatch(r"\d+~\d+", tokens[0]) and re.fullmatch(r"\d", tokens[1]))
        if joinable and single is not None:
            return [single], ""
        try:
            return [parse_value(tokens[0]), parse_value(tokens[1])], "교직"
        except ValueError:
            if single is not None:
                return [single], ""
            raise
    return [parse_value(clean(raw))], ""


def fix_name(name: str) -> str:
    """세로 글자 '전기'가 '전공필수'로 읽힌 이름을 고친다(고친 이름이 아는 학과일 때만)."""
    if name.startswith("전공필수"):  # 이 편람에서 일관되게 나타나는 깨짐(전기전자…)
        name = "전기" + name[len("전공필수"):]
    name = name.replace("(전공필수", "(전기")
    if name.startswith("(") and name.endswith(")"):  # 학부 이름이 앞 쪽에만 있고 전공 이름만 남은 줄
        known, score = match_dept(name[1:-1])
        name = known if score >= 0.8 else name[1:-1]
    return name


def match_dept(name: str) -> tuple[str | None, float]:
    """아는 학과 이름 중 가장 비슷한 것과 비슷한 정도(0~1, 같으면 1.0)를 돌려준다."""
    norm = re.sub(r"[\s()·・]", "", name).replace("교직", "").replace("편입", "")
    if norm in KNOWN_NORM:
        return KNOWN_NORM[norm], 1.0
    best = difflib.get_close_matches(norm, KNOWN_NORM, n=1, cutoff=0.0)
    if not best:
        return None, 0.0
    return KNOWN_NORM[best[0]], difflib.SequenceMatcher(None, norm, best[0]).ratio()


def low(v: list[int | None] | None) -> int:
    """값의 최솟값(값이 없으면 0)."""
    return 0 if v is None else v[0]


def high(v: list[int | None] | None) -> int | None:
    """값의 최댓값(값이 없으면 0, 상한이 없으면 None)."""
    return 0 if v is None else v[1]


def check(values: dict[str, list[int | None] | None]) -> list[str]:
    """한 줄의 부분합이 합계(교양계·최소전공 소계·전공계·졸업)와 맞는지 검산해 맞지 않는 까닭을 모은다."""
    problems = []

    def total(keys: list[str], use_high: bool = False) -> int | None:
        out = 0
        for k in keys:
            v = values.get(k)
            if use_high:
                if v is not None and v[1] is None:
                    return None
                out += high(v)
            else:
                out += low(v)
        return out
    ge = [k for k in ("기초교양필수", "기초교양선택", "균형교양", "소양교양필수", "소양교양선택",
                      "공통기초교양", "학문기초교양", "핵심교양", "일반교양") if k in values]
    if values.get("교양계") and ge:
        if total(ge) > low(values["교양계"]):
            problems.append(f"교양 부분합 {total(ge)} > 교양계 {low(values['교양계'])}")
    mm = [k for k in ("전공필수", "전공선택", "전공기초", "콜라주", "전공핵심") if k in values]
    if values.get("최소전공인정") and mm and total(mm) > low(values["최소전공인정"]):
        problems.append(f"최소전공 부분합 {total(mm)} > 소계 {low(values['최소전공인정'])}")
    if values.get("전공계") and values.get("최소전공인정"):
        if low(values["최소전공인정"]) + low(values.get("전공심화")) > low(values["전공계"]) + 0:
            problems.append("최소전공+심화 > 전공계")
    grad = values.get("졸업")
    if grad:
        parts = ["교양계", "전공계", "교직", "일반선택", "공유대학"]
        lo = total(parts)
        hi = total(parts, use_high=True)
        if lo > grad[0] or (hi is not None and hi < grad[0]):
            problems.append(f"졸업 {grad[0]}: 부분 최소합 {lo}, 최대합 {hi}")
    return problems


records = []
year = college = None
with pdfplumber.open(pdf_path) as pdf:
    for n in range(first, last + 1):
        page = pdf.pages[n - 1]
        marks = []
        for m in page.search(YEAR.pattern, regex=True):
            marks.append((m["top"], "year", YEAR.search(m["text"]).group(1)))
        for m in page.search(r"○\s*\S+(?:대학|학부|학과)", regex=True):
            name = COLLEGE.search(m["text"])
            if name:
                marks.append((m["top"], "college", name.group(1)))
        marks.sort()
        for table in page.find_tables():
            top = table.bbox[1]
            for y, kind, value in marks:
                if y < top:
                    if kind == "year":
                        year = int(value)
                    else:
                        college = value
            rows = table.extract()
            if not rows or len(rows[0]) < 8:
                continue
            head = []
            for row in rows:
                cells = [c for c in row[1:] if clean(c)]
                numeric = sum(bool(re.fullmatch(r"[\d~\-]+", clean(c))) for c in cells)
                if cells and numeric >= max(3, len(cells) * 0.6):
                    break
                head.append([c or "" for c in row])
            keys, paths = header_keys(head) if head else ([], [])
            if "졸업" not in keys:
                continue
            name_cols = [i for i, k in enumerate(keys) if k == "name"]
            var_col = keys.index("variant") if "variant" in keys else None
            parent = child = ""
            for row in rows[len(head):]:
                names = [clean(row[i]) for i in name_cols]
                if not any(clean(c) for c in row):
                    continue
                values_cells = {k: row[i] for i, k in enumerate(keys) if k and k not in ("name", "variant")}
                if not any(clean(v) for v in values_cells.values()):
                    continue
                if names and names[0]:
                    parent = names[0]
                    child = names[-1] if len(names) > 1 and names[-1] else ""
                elif len(names) > 1 and names[-1]:
                    child = names[-1]
                variant = clean(row[var_col]) if var_col is not None else ""
                try:
                    cells = {k: parse_cell(v) for k, v in values_cells.items()}
                    parsed = {k: v for k, (v, _) in cells.items()}
                    kinds = {kind for _, kind in cells.values() if kind}
                except ValueError as error:
                    records.append({"year": year, "college": college, "name": child or parent, "variant": variant,
                                    "page": n, "values": {}, "check": [f"값을 읽지 못함: {error}"],
                                    "raw": [clean(c) for c in row]})
                    continue
                count = max(len(v) for v in parsed.values())
                full = fix_name(f"{parent}({child})" if child and child != parent else parent)
                teaching = "교직" in full
                full = re.sub(r"\(교직(과정)?\)", "", full)
                if full.count("(") > full.count(")"):
                    full += ")"
                if full in ("복수전공", "2급이상교사자격증소지자") or not full:
                    continue
                for index in range(count):
                    values = {k: (v[index] if len(v) > index else v[0]) for k, v in parsed.items()}
                    base = "" if variant in ("-", "") else variant
                    if index == 0:
                        var = base + (" 교직과정" if teaching and count == 1 and values.get("교직") else "")
                    else:
                        extra = "편입" if "편입" in kinds else "교직과정"
                        var = f"{base} {extra}".strip()
                    dept, score = match_dept(full)
                    problems = check(values)
                    if re.search(r"전공필수|^\W", full):
                        problems.append("학과 이름 칸이 깨짐(세로 글자)")
                    records.append({"year": year, "college": college, "name": full, "dept": dept if score >= 0.8 else None,
                                    "variant": var.strip(), "page": n, "values": values,
                                    "check": problems, "raw": [clean(c) for c in row]})

Path(out_path).write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
by_year = {}
for r in records:
    by_year.setdefault(r["year"], [0, 0])
    by_year[r["year"]][0] += 1
    by_year[r["year"]][1] += bool(r["check"])
print("records", len(records), "by year (rows, flagged):", dict(sorted(by_year.items())))
