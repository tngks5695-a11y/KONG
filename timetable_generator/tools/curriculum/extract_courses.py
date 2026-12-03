"""학과 PDF의 '전공과목 현황' 표를 JSON으로 뽑는다(개발용, 한 번만 실행).

사용: python -I extract_courses.py <편람 폴더> <출력 json>

표의 줄 구분선이 점선이라 표 인식이 행을 나누지 못한다. 그래서
- 열 경계는 표 칸의 세로선(x)에서, 열 이름은 머리글 글자로 정하고,
- 행은 교과목번호(7자리) 글자의 위치로 나눈 뒤 같은 높이 범위의 글자를 열마다 모으고,
- 세로로 합친 '이수구분' 칸은 첫 열 칸의 위아래 범위로 과목에 붙인다(빈 칸이면 앞 쪽에서 이어짐).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pdfplumber

if TYPE_CHECKING:
    from pdfplumber.page import Page
    from pdfplumber.table import Table

root, out = Path(sys.argv[1]), Path(sys.argv[2])
CODE = re.compile(r"^\d{7}$")
TERM = re.compile(r"(\d)\s*-\s*(\d)")
CRED = re.compile(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)")
MARKS = {"*": "부전공필수", "☆": "평생교육사", "◆": "소단위전공", "#": "신설", "※": "기타"}


def column_roles(table: Table, words: list[dict[str, Any]], header_bottom: float) -> list[tuple[float, float, str]]:
    """표 칸의 세로선으로 열 경계를 정하고, 머리글 글자로 열마다 역할(code·name·term·credits 등)을 붙인다."""
    xs = sorted({round(c[0], 1) for c in table.cells} | {round(c[2], 1) for c in table.cells})
    bounds = []
    for left, right in zip(xs, xs[1:]):
        if right - left > 6:
            bounds.append((left, right))
    roles = []
    for left, right in bounds:
        head = "".join(w["text"] for w in words
                       if table.bbox[1] - 1 <= w["top"] < header_bottom and left <= (w["x0"] + w["x1"]) / 2 < right)
        if "번" in head or "호" in head:
            role = "code"
        elif "교과목명" in head or "영문" in head:
            role = "name"
        elif "학년" in head:
            role = "term"
        elif "학점" in head or "실습" in head:
            role = "credits"
        elif "특성" in head:
            role = "feature"
        elif "트랙" in head:
            role = "track"
        elif "비고" in head:
            role = "note"
        elif "구분" in head or "이수" in head:
            role = "kind"
        else:
            role = "?"
        roles.append((left, right, role))
    return roles


def kind_spans(page: Page, table: Table) -> list[tuple[float, float, str]]:
    """첫 열 칸(세로로 합친 '이수구분')마다 위·아래 위치와 글자를 위에서부터 돌려준다."""
    left = min(c[0] for c in table.cells)
    spans = []
    for cell in table.cells:
        if abs(cell[0] - left) < 2:
            label = re.sub(r"\s+", "", page.crop(cell).extract_text() or "")
            spans.append((cell[1], cell[3], label))
    return sorted(spans)


def split_name(raw: str) -> tuple[str, str, list[str]]:
    """'한글명(영문명)'과 표시 기호가 섞인 칸을 한글 이름(공백 없이), 영문 이름, 표시 기호의 뜻 목록으로 나눈다."""
    flags = sorted({MARKS[ch] for ch in raw if ch in MARKS})
    body = re.sub(r"[*☆◆#※]", "", raw).strip()
    m = re.match(r"^(.*?)\s*\((.*)\)?\s*$", body)
    korean, english = body, ""
    if m and re.search(r"[A-Za-z]", m.group(2) or ""):
        korean, english = m.group(1), (m.group(2) or "").rstrip(")")
    return re.sub(r"\s+", "", korean), english.strip(), flags


result = {}
for pdf_path in sorted(root.glob("*/*.pdf")):
    if "교육목표" in pdf_path.name or pdf_path.name.startswith("00_"):
        continue
    dept = re.sub(r"\s*\(p\d+-\d+\)$", "", re.sub(r"^\d+_", "", pdf_path.stem))
    college = re.sub(r"^\d+_", "", pdf_path.parent.name)
    courses, problems, kind = [], [], ""
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            text = re.sub(r"\s+", "", page.extract_text() or "")
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
            for table in page.find_tables():
                x0, top, x1, bottom = table.bbox
                inside = [w for w in words if x0 - 1 <= w["x0"] and w["x1"] <= x1 + 1 and top - 1 <= w["top"] <= bottom + 1]
                codes = sorted((w for w in inside if CODE.match(w["text"])), key=lambda w: w["top"])
                if not codes:
                    continue
                first_top = codes[0]["top"]
                heads = [w["bottom"] for w in inside if w["top"] < first_top - 4
                         and any(k in w["text"] for k in ("학년", "실습", "특성", "트랙", "비고", "번", "호", "영문", "구분", "학점"))]
                header_bottom = max(heads) + 1 if heads else first_top - 12
                roles = column_roles(table, inside, header_bottom)
                role_names = [r for _, _, r in roles]
                if "code" not in role_names or "name" not in role_names:
                    continue
                code_col = next((left, right) for left, right, role in roles if role == "code")
                codes = [w for w in codes if code_col[0] - 1 <= w["x0"] < code_col[1]]
                spans = kind_spans(page, table)
                centers = [(w["top"] + w["bottom"]) / 2 for w in codes]
                for i, word in enumerate(codes):
                    # 번호는 칸 가운데에 있으므로 이웃 번호와의 중간선으로 행을 나눈다(두 줄 과목명 포함).
                    y0 = header_bottom if i == 0 else (centers[i - 1] + centers[i]) / 2
                    y1 = (centers[i] + centers[i + 1]) / 2 if i + 1 < len(codes) else bottom
                    row = {}
                    for left, right, role in roles:
                        parts = [w for w in inside if y0 <= (w["top"] + w["bottom"]) / 2 < y1
                                 and left <= (w["x0"] + w["x1"]) / 2 < right]
                        parts.sort(key=lambda w: (round(w["top"]), w["x0"]))
                        row[role] = " ".join(w["text"] for w in parts)
                    center = (word["top"] + word["bottom"]) / 2
                    label = next((lab for a, b, lab in spans if a <= center < b), "")
                    if label and "구분" not in label:
                        kind = label
                    name, english, flags = split_name(row.get("name", ""))
                    term = TERM.search(row.get("term", "").replace(" ", ""))
                    cred = CRED.search(row.get("credits", "").replace(" ", ""))
                    if not name or not cred:
                        problems.append(f"{word['text']} {name}: 학기·학점을 읽지 못함 {row}")
                    courses.append({
                        "code": word["text"], "name": name, "english": english, "kind": kind,
                        "year": int(term.group(1)) if term else None, "term": int(term.group(2)) if term else None,
                        "credits": float(cred.group(1)) if cred else None,
                        "theory": float(cred.group(2)) if cred else None,
                        "practice": float(cred.group(3)) if cred else None,
                        "feature": re.sub(r"\s+", "", row.get("feature", "")), "track": re.sub(r"\s+", "", row.get("track", "")),
                        "note": row.get("note", "").strip(), "flags": flags,
                    })
    seen, unique = set(), []
    for course in courses:
        if course["code"] not in seen:
            seen.add(course["code"])
            unique.append(course)
    result[dept] = {"college": college, "file": pdf_path.name, "courses": unique, "problems": problems}
out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
empty = [d for d, v in result.items() if not v["courses"]]
print("departments", len(result), "with courses", len(result) - len(empty), "total courses", sum(len(v["courses"]) for v in result.values()))
print("no table:", empty)
print("with problems:", {d: len(v["problems"]) for d, v in result.items() if v["problems"]})
