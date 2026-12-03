"""공통 파일의 '교양과정 교과목 목록표'(p102-116)를 JSON으로(개발용). 사용: python -I extract_general.py <공통 pdf> <출력 json>"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

import pdfplumber

CODE = re.compile(r"^\d{7}$")
CRED = re.compile(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)")


def t(cell: str | None) -> str:
    """칸 글자에서 공백·줄바꿈을 모두 뺀다(빈 칸은 '')."""
    return re.sub(r"\s+", "", cell or "")


courses, curriculum, area = [], "", ""
with pdfplumber.open(sys.argv[1]) as pdf:
    for n in range(102, 117):
        for table in pdf.pages[n - 1].extract_tables():
            for row in table:
                cells = [t(c) for c in row] + [""] * (11 - len(row))
                if "교과목명" in cells[3] or "교육과정" in cells[1] or "학년도" in cells[7]:
                    continue  # 쪽마다 되풀이되는 머리글
                if cells[1] and not CODE.match(cells[4]):
                    curriculum = cells[1]
                if cells[2] and not CODE.match(cells[4]):
                    area = cells[2]
                if not CODE.match(cells[4]):
                    continue
                cred = CRED.search(cells[5])
                courses.append({
                    "code": cells[4], "name": (row[3] or "").replace("\n", " ").strip(), "credits": float(cred.group(1)) if cred else None,
                    "curriculum": curriculum, "area": area,
                    "class_21_24": cells[7], "class_17_20": cells[8], "class_11_16": cells[9], "note": cells[10], "page": n,
                })
Path(sys.argv[2]).write_text(json.dumps(courses, ensure_ascii=False, indent=1), encoding="utf-8")
print("courses", len(courses), "unique codes", len({c["code"] for c in courses}))
print("curriculum", Counter(c["curriculum"] for c in courses).most_common())
print("area", Counter(c["area"] for c in courses).most_common(15))
print("21~24", Counter(c["class_21_24"] for c in courses).most_common(12))
