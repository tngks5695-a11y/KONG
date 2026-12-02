#!/usr/bin/env sh
# 수강신청 시간표 자동 생성기 실행(macOS·Linux).
# 처음 한 번 .venv 가상 환경을 만들고 필요한 패키지를 설치한 뒤, 브라우저로 화면을 연다.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
    python3 -m venv .venv
fi
. .venv/bin/activate
python -m pip install --quiet --disable-pip-version-check -r requirements.txt
python -m streamlit run timetable/app.py "$@"
