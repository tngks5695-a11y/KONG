"""추출 결과를 프로그램 데이터(data/curriculum/*.json)로 묶는다(개발용).
사용: python -I bundle_curriculum.py <추출 폴더> <출력 폴더>"""
import json
import re
import sys
from pathlib import Path

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
SOURCE = "국립공주대학교 「2026학년도 적용 교육과정 편람」(교무과, 2026.09.16 게시)"
HANGUL = re.compile(r"[가-힣]")

reqs = json.loads((src / "requirements_raw.json").read_text(encoding="utf-8"))
rows = []
for r in reqs:
    if r["year"] < 2021 or not r.get("values"):
        continue
    values = {k: v for k, v in r["values"].items() if v is not None}
    if "졸업" not in values:
        continue
    rows.append({"year": r["year"], "college": r["college"], "name": r["name"], "dept": r.get("dept"),
                 "variant": r.get("variant", ""), "page": r["page"], "values": values, "notes": r["check"]})
(dst / "requirements.json").write_text(json.dumps(
    {"source": SOURCE + " 00_공통 p22-100 '단과대학(학과)별 졸업소요학점 구성표'",
     "note": "자동 추출. notes는 표의 합계가 맞지 않거나 칸이 깨진 줄(편람 원문과 대조 필요).", "rows": rows},
    ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

courses = json.loads((src / "courses_2026.json").read_text(encoding="utf-8"))
out = {}
for dept, data in courses.items():
    items = []
    for c in data["courses"]:
        name = c["name"] if HANGUL.search(c["name"] or "") and ")" not in (c["name"] or "") else ""
        items.append({"code": c["code"], "name": name, "kind": c["kind"], "year": c["year"], "term": c["term"],
                      "credits": c["credits"], "feature": c["feature"], "track": c["track"], "note": c["note"],
                      "flags": c["flags"]})
    out[dept] = {"college": data["college"], "courses": items}
(dst / "courses_2026.json").write_text(json.dumps(
    {"source": SOURCE + " 학과별 '전공과목 현황'(2026학년도 입학자부터 적용)",
     "note": "자동 추출. 이름을 읽지 못한 과목은 name이 비어 있다(개설강좌의 같은 과목코드 이름으로 채운다).",
     "departments": out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

general = json.loads((src / "general_courses.json").read_text(encoding="utf-8"))
for g in general:
    g.pop("page", None)
    g["class_21_24"] = g["class_21_24"].replace("제5영", "제5영역").replace("영역역", "영역")
(dst / "general_courses.json").write_text(json.dumps(
    {"source": SOURCE + " 00_공통 p102-116 '교양과정 교과목 목록표'", "courses": general},
    ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
for f in sorted(dst.glob("*.json")):
    print(f.name, f.stat().st_size)
print("requirement rows", len(rows), "years", sorted({r["year"] for r in rows}), "departments", len(out))
