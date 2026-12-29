# 다이브 로그북 앱 계획

2026-12-29 기준이에요. 물속에서 재는 앱이 아니라 **다녀온 기록을 모아서 분석하는 앱**으로 방향을 바꿨어요. 예전 계획(워치 실시간 측정)은 git 기록 `525177c`에 있어요.

- **확인**: 공식 문서 원문을 읽었어요.
- **사용자 글**: 다른 다이버가 포럼에 쓴 원문을 읽었어요. 앱이 바뀌면 달라질 수 있어요.
- **검색으로만 확인**: 원문을 못 열고 검색 결과 요약만 봤어요.
- **미확인**: 실제 파일이나 실제 기기로만 알 수 있어요.

## 1. 무엇이 달라졌나요

| | 예전 | 지금 |
|---|---|---|
| 하는 일 | 물속에서 수심을 재고 경고해요 | 로그북을 불러와서 분석해요 |
| 측정 | 직접 만든 워치 앱 | Oceanic+나 Apple Watch가 이미 하고 있어요 |
| 기기 | iPhone + Apple Watch | iPhone만 |
| Apple 승인 | 40m 수심 권한이 필요했어요 | 필요 없어요 |
| 안전 | 앱이 틀리면 위험했어요 | 잠수 중에는 쓰지 않아요 |

그래서 워치 앱, 실시간 경고, 무감압 한계(NDL), 6m·40m 권한은 뺐어요. `40m-request.md`는 직접 재는 기능을 다시 넣을 때만 필요해요.

## 2. 진행 순서

| 단계 | 만드는 것 | 확인 방법 | 준비물 |
|---|---|---|---|
| 1 (끝) | iPhone 전체 화면, 분석, 직접 쓰기, 가짜 기록 20개 | 계산 테스트, 화면 테스트, 스크린샷 | 없음 |
| 2 | Oceanic+ 파일과 Apple 건강에서 불러오기, CSV·UDDF 내보내기 | 진짜 파일로 테스트 | **Oceanic+에서 내보낸 파일 하나** |
| 3 | 내 iPhone에서 써 보며 고치기 | 실기 | iPhone에 설치할 방법 (아래) |
| 4 | 앱 아이콘, 이름 확정, App Store 출시 | 심사 | 유료 개발자 계정(연 99달러) |

3단계 설치 방법은 두 가지예요. Mac이 있으면 무료 계정으로 바로 넣을 수 있지만, 7일마다 다시 설치해야 해요([문서][free]). Mac이 없으면 유료 계정으로 GitHub에서 서명하고 TestFlight에 올려서 받아요. 방법은 공식 문서로 **확인**했고([서명][ghsign], [올리기][upload]), 실제로 올려 보지는 않았어요.

## 3. Oceanic+ 기록을 불러오는 방법

Oceanic+에는 다른 앱이 접속하는 공식 통로를 찾지 못했어요. 비밀번호를 받아 대신 로그인하는 방식은 쓰지 않을게요. 대신 두 길을 합쳐요.

| 길 | 가져오는 것 | 상태 |
|---|---|---|
| Oceanic+ 파일 (UDDF) | 날짜, 장소와 GPS, 시간, 최대 수심 | 로그북에서 UDDF로 내보낼 수 있어요. **확인** ([FAQ][ofaq], [2.0 업데이트][oup]). 모든 다이브가 파일 하나에 담기고, 내려받는 링크가 메일로 와요. **사용자 글** ([2023년 9월][sb20]) |
| Apple 건강 | 수심 그래프, 수온, 심박 | Ultra는 다이브 중 수심과 수온을 건강 앱에 자동으로 남겨요. **확인** ([수심][hkdepth], [수온][hktemp]) |

- 같은 시각의 기록은 하나로 합쳐요. Oceanic+ 파일을 바로 읽었더니 수심 그래프가 비어 있었다는 [제보][sub279]가 있어서(검색으로만 확인), 그래프는 건강 앱에서 가져와요.
- **탱크 압력은 워치가 못 재요.** Oceanic+ 로그북에 시작·끝 압력을 적을 수는 있어요. **확인** ([1.1.5 업데이트][oup]). 그런데 내보낸 파일에는 공기 사용량이 없었다고 해요. **사용자 글** ([2023년 9월][sb20]). 지금 버전도 그런지는 **미확인**이에요. 없으면 이 앱에서 두 숫자를 직접 넣어요.
- 내보낸 파일의 시간대가 잘못 적혀 있었다고 해요(하와이 -10:00이 -00:10으로). **사용자 글** ([2023년 9월][sb20]). 한국은 9시간이 9분으로 읽혀서 건강 앱 기록과 어긋나게 돼요. 진짜 파일로 확인하고, 지금도 그러면 바로잡아서 읽어요.
- 건강 앱 권한은 거절돼도 앱이 알 수 없어요([문서][hkauth]). 기록이 0개면 권한을 켜는 방법을 알려줄게요.
- 무료 개발자 계정으로도 건강 앱을 쓸 수 있어요. **확인** ([지원 표][cap])

## 4. 화면

탭은 홈, 기록, 설정 세 개예요.

| 화면 | 내용 (가장 큰 것부터) | 아래 고정 버튼 |
|---|---|---|
| 첫 실행 1. 활동 | 스쿠버, 프리다이빙, 스노클링 | 안전 안내 보기 |
| 첫 실행 2. 안전 | "인증된 다이브 컴퓨터와 함께 쓰고, 혼자 들어가지 마세요." | 알겠어요, 계속하기 |
| 첫 실행 3. 가져올 곳 | Oceanic+ 파일, Apple 건강 | 시작하기 |
| 홈 | **몇 깡인지**, 이번 달, 달마다 횟수, 최근 호흡량(프리다이빙은 최고 수심), 물에서 보낸 시간, 가장 깊은 수심, 많이 간 곳, 마지막 다이브 | 기록 가져오기 |
| 호흡량 | 최근 5깡 평균과 달라진 양. 순서·수온·수심별 그래프, 장소별 평균 | |
| 프리다이빙 | 내 최고 수심과 시간, 날마다 달라진 그래프, 장소별 최고 | |
| 다녀온 곳 | 지도 위에 깡수(가까운 곳은 한 점으로 묶어요), 장소마다 가장 깊은 수심 | |
| 기록 목록 | 월별 묶음. 한 줄에 장소, 모드, 최대 수심, 시간 | |
| 기록 상세 | 최대 수심, 수심 그래프(훑으면 그 순간의 수심·수온·심박), 지도, 사진, 메모. 스쿠버는 호흡량, 상승 속도, 안전정지. 프리다이빙은 회차별 기록, 스노클링은 잠수 횟수. 직접 쓴 기록만 고칠 수 있어요 | |
| 공기 기록 (시트) | 시작·끝 압력, 탱크. 넣는 즉시 저장 버튼에 호흡량이 보여요 | 호흡량 분당 17.7L로 저장하기 |
| 가져오기 (시트) | Oceanic+ 파일(2단계), Apple 건강(2단계), 직접 쓰기 | |
| 직접 쓰기 (시트) | 활동, 들어간 시각, 장소, 최대 수심, 시간, 수온. 직접 쓴 기록을 고칠 때도 이 화면이에요 | 기록 저장하기 |
| 설정 | 단위, 자주 쓰는 탱크, 건강 앱(2단계), 내보내기(2단계), 안전 안내 | |

## 5. 분석 규칙

| 숫자 | 계산 | 근거 |
|---|---|---|
| 깡 | 스쿠버 다이브 하나 = 공기통 하나 = 1깡 | [다이버 인터뷰][kkang], 검색으로만 확인 |
| 분당 호흡량 | 쓴 압력 × 탱크 크기 ÷ 시간 ÷ (평균 수심 ÷ 10 + 1) | DAN의 RMV 계산식 ([원문][dan]). DAN 예시(22L)를 테스트로 넣었어요 |
| 줄었어요·늘었어요 | 최근 5깡 평균 − 그 앞 5깡 평균 | 10깡이 안 되면 비교하지 않아요 |
| "물이 찰수록 많이 마셔요" | 기록 8개 이상, 상관계수 0.5 이상일 때만 | 제가 정한 기준이에요. 함께 움직인다는 뜻이고, 원인이라는 뜻은 아니에요 |
| 가장 빠른 상승 | 10초 넘는 구간의 평균. 분당 9m를 넘으면 표시 | 9m는 요청하신 값 |
| 안전정지 | 10m보다 깊이 다녀온 뒤 3~6m에 머문 시간. 3분이 안 되면 표시 | 3분은 요청하신 값 |
| 잠수 한 번 (프리다이빙, 스노클링) | 1m 아래로 5초 넘게. 프리다이빙은 휴식이 앞 잠수의 2배보다 짧으면 표시 | 요청하신 값 |
| 하강·상승 속도 | 1m와 가장 깊은 곳의 90% 사이에서만 재요 | 바닥에 머문 시간을 빼려고 제가 정했어요 |

호흡량은 지난 기록을 돌아보는 숫자예요. 공기 계획에 쓰지 않게 화면에도 "공기 계획은 잔압계를 보고 정하세요"라고 적었어요.

## 6. 데이터와 폴더

기록은 iPhone 안에만 저장해요(SwiftData). 서버와 로그인은 없어요.

| Dive | 내용 |
|---|---|
| `mode`, `start`, `duration`, `maxDepth`, `averageDepth`, `temperature`, `longest` | 목록과 그래프에 쓰는 요약값 |
| `place`, `latitude`, `longitude` | 장소 |
| `tankLiters`, `tankStart`, `tankEnd` | 탱크 하나. 더블 탱크는 아직 안 돼요 |
| `log` | 시간에 따른 수심·수온·심박 |
| `note`, `photos` | 메모, 사진 사본 |

값은 항상 m, ℃, bar, L로 저장하고 화면에서만 바꿔요.

```
dive/
├─ DiveLog.xcodeproj   iPhone 앱
├─ App/                화면, 저장 모델, 가짜 기록(개발용 빌드에만 들어가요)
├─ Core/               계산만 있는 코드. 앱과 테스트가 함께 써요
├─ CoreTests/          계산 테스트 (Package.swift로 실행)
└─ UITests/            모든 화면을 눌러 보고 사진을 남기는 테스트
```

올릴 때마다 GitHub Actions(`.github/workflows/dive.yml`)가 테스트, 빌드, 스크린샷까지 해요. 화면 테스트는 iOS 26의 iPhone 17 Pro와, 지원하는 가장 낮은 조건인 iOS 18의 iPhone SE에서 돌려요. 공개 저장소라 무료예요. ([문서][gha])

## 7. 디자인

- 요청하신 색과 규칙을 그대로 썼어요. 파랑과 빨강 글자는 흰 배경 대비가 3.71:1이라 굵은 글씨에만 써요. ([Apple 기준][a11y])
- 회색 면 위의 작은 글자는 `#6B7684` 대신 `#4E5968`을 써요. 앞의 색은 4.19:1이라 조금 모자라요.
- 다크 모드 색은 요청에 없어서 제안값이에요. 배경 `#101114`, 면 `#1D1F24`, 제목 `#F2F4F6`, 본문 `#C3C9D1`, 보조 `#9BA3AE`, 파랑 `#5B9DFB`, 경고 `#FF6B76`.

## 8. 이름

임시로 **몇깡**을 넣었어요. 직접 쓰신 말이고, 앱을 열면 가장 크게 보이는 숫자가 깡수라서 잘 맞아요.

걸리는 점은 세 가지예요. 프리다이빙과 스노클링은 공기통을 안 쓰고, '카드깡'이 떠오를 수 있고, 상표는 **미확인**이에요. 표시 이름은 프로젝트 설정 한 곳에만 있어서 언제든 바꿀 수 있어요.

Bundle ID는 첫 빌드를 App Store에 올린 뒤에는 못 바꿔요. 지금은 자리만 잡아 둔 `com.example.divelog`라서 3단계 전에 정해야 해요. ([문서][bundle])

[ofaq]: https://www.oceanicworldwide.com/faqs/
[oup]: https://www.oceanicworldwide.com/oceanicplus-app-updates/
[sb20]: https://scubaboard.com/community/threads/oceanic-2-0-is-released.638129/
[sub279]: https://github.com/submersion-app/submersion/issues/279
[hkdepth]: https://developer.apple.com/documentation/healthkit/hkquantitytypeidentifier/underwaterdepth
[hktemp]: https://developer.apple.com/documentation/healthkit/hkquantitytypeidentifier/watertemperature
[hkauth]: https://developer.apple.com/documentation/healthkit/authorizing-access-to-health-data
[cap]: https://developer.apple.com/help/account/reference/supported-capabilities-ios/
[kkang]: https://news.cauon.net/news/articleView.html?idxno=24495
[dan]: https://dan.org/alert-diver/article/estimating-your-air-consumption/
[gha]: https://docs.github.com/en/actions/reference/runners/github-hosted-runners
[free]: https://developer.apple.com/help/account/basics/about-your-developer-account/
[ghsign]: https://docs.github.com/en/actions/how-tos/deploy/deploy-to-third-party-platforms/sign-xcode-applications
[upload]: https://developer.apple.com/help/app-store-connect/manage-builds/upload-builds/
[a11y]: https://developer.apple.com/design/human-interface-guidelines/accessibility
[bundle]: https://developer.apple.com/help/app-store-connect/reference/app-information/app-information/
