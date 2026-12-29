# 다이빙 앱 0단계: 계획

2026-12-29 기준이에요. 코드는 아직 없어요.

- **확인**: 공식 문서 원문을 읽었어요.
- **검색으로만 확인**: 원문을 못 열고 검색 결과 요약만 봤어요. 다른 앱 소개(FreeDive Ultra, Dive Free)와 이름 검색이에요.
- **미확인**: 문서에 없거나, 실제 워치로만 알 수 있어요.
- **제안값**: 요청에 없어서 제가 정한 값이에요. 바꿔도 돼요.

## 1. 계획을 바꾸는 사실

| 사실 | 그래서 |
|---|---|
| **6m 권한으로는 스쿠버를 넣을 수 없어요.** 개발자 라이선스 3.3.8 E는 이 권한을 "스쿠버 앱"과 "한계 수심 아래로 내려가는 활동"에 쓰지 못하게 해요. ([원문][pla]) | 6m 빌드에는 스노클링만 넣어요. 3단계 범위와 같아요. |
| **무료 계정은 6m 권한도 쓸 수 없어요.** 유료 프로그램(연 99달러) 전용이에요. ([지원 표][cap], [가입][enroll]) | 1·2단계는 계정 없이 하고, 3단계 전에 가입해요. |
| **40m 승인은 오래 걸릴 수 있고, 인증을 요구할 수 있어요.** 배포용 신청서에 EN 13319 독립기관 인증 항목이 있다는 개발자 글이 있고, 다이빙 앱 Dive Free의 소개에도 같은 조건이 있어요(검색 결과 기준). 5주, 107일째 답이 없다는 글도 있어요. 신청서 원문은 로그인해야 보여서 **미확인**이에요. ([포럼][forum]) | 가입하면 바로 신청하되, 일정은 승인에 기대지 않아요. 스노클링을 먼저 완성해요. |
| **이 작업 환경은 리눅스라 Xcode가 없어요.** 대신 공개 저장소는 GitHub의 표준 macOS 러너가 무료예요. ([GitHub 문서][gha]) | 로직은 여기서 `swift test`로 확인해요(동작 확인함). 앱 빌드와 스크린샷은 GitHub Actions로 만들어요. |
| **워치와 iPhone 사이 파일 전송은 시뮬레이터에서 동작하지 않아요.** ([문서][wcfile]) | 4단계는 실제 기기로 직접 확인해 주셔야 해요. 3·4단계에는 Xcode가 깔린 Mac이 필요해요. |

## 2. 진행 순서

요청서가 4단계에서 끝나서 프리다이빙, 스쿠버, NDL이 빠져 있었어요. 5~7단계로 붙였어요.

| 단계 | 만드는 것 | 확인 방법 | 준비물 |
|---|---|---|---|
| 1 | 디자인 요소, iPhone 전체 화면, 샘플 20개, CSV·UDDF | 로직 테스트, 스크린샷(라이트, 다크, 큰 글씨) | 없음 |
| 2 | 워치 화면, 판정 로직, 가짜 다이브 4종 | 가짜 다이브마다 기대값 테스트, 스크린샷 | 없음 |
| 3 | 실제 센서, 스노클링, 심박, 위치 | 얕은 물 실기 | 유료 계정, Mac, iPhone, Ultra 2 |
| 4 | iPhone 동기화 | 실기 | 3단계와 같음 |
| 5 (추가) | 프리다이빙 실기 | 6m 넘는 실기 | 40m 개발용 승인 |
| 6 (추가) | 스쿠버 실기, NDL 검증표 | 인증된 다이브 컴퓨터와 비교 | 40m 개발용 승인, NDL은 본인 승인 |
| 7 (추가) | 출시 준비 | App Store 심사 | 스노클링만이면 6m로 가능, 전체는 40m 배포용 승인 |

40m 승인이 안 나올 때의 대안도 있어요. FreeDive Ultra는 6m 권한으로 출시하고, 물에서 나온 뒤 건강 앱에 남은 실제 수심으로 기록을 고친다고 해요(검색 결과로만 봤고 원문은 못 열었어요). 하지만 라이선스 문구와 부딪힐 수 있어서 기본 계획에는 넣지 않았어요.

## 3. 폴더 구조

기존 Python 파일은 건드리지 않고 `dive/` 안에만 만들어요.

```
dive/
├─ PLAN.md, 40m-request.md
├─ Dive.xcodeproj          iPhone 앱 + 워치 앱 + 스크린샷용 UI 테스트
├─ Config.xcconfig         DEPTH = shallow 또는 full   ← 이 한 줄로 6m와 40m를 바꿔요
├─ DiveCore/               순수 Swift 패키지. 화면과 센서 코드가 없어 리눅스에서도 테스트돼요
│  ├─ Sources/DiveCore/
│  │  ├─ Sample.swift        1초 기록 한 줄, 기록 파일 읽기·쓰기
│  │  ├─ DivePlan.swift      모드와 알림 설정 (iPhone → 워치)
│  │  ├─ DepthSensor.swift   센서 프로토콜
│  │  ├─ MockSensor.swift    가짜 다이브 4종
│  │  ├─ DiveEngine.swift    입수·출수, 횟수, 속도, 안전정지, 경고, 끊김 판정
│  │  └─ Export.swift        CSV, UDDF
│  └─ Tests/DiveCoreTests/
├─ Shared/                 두 앱이 함께 쓰는 색, 글꼴, 버튼, 단위 표시
├─ Phone/                  화면마다 파일 하나, SwiftData 모델, 동기화
└─ Watch/                  화면, 실제 센서, 수심 세션, 심박, 위치, 동기화, 권한 파일 2개
```

- **권한 전환**: `DEPTH`를 `full`로 바꾸면 권한 파일과 "프리다이빙·스쿠버 코드를 넣을지"가 함께 바뀌어요. 심사 지침 2.5.19가 숨겨진 기능을 금지해서, 6m 빌드에는 두 모드를 아예 넣지 않아요. ([지침][review]) 1·2단계는 시뮬레이터라 `full`로 두고 세 모드를 모두 보여드리고, 3단계 실기에서 `shallow`로 바꿔요.
- **모의 센서**: 시뮬레이터 빌드에만 들어가요. 실제 워치에 가짜 수심이 뜰 일이 없어요.

## 4. 데이터 모델

원칙은 하나예요. **워치가 만든 기록 파일이 원본이고, 나머지는 거기서 계산해요.**

### 기록 파일 (워치)

다이브 하나에 텍스트 파일 하나예요. 10초마다 파일 끝에 이어 붙여요.

```
{"id":"…","mode":"snorkel","start":"2026-12-29T01:20:00Z"}
{"t":0,"d":0.4,"w":18.6,"h":92,"lat":33.24,"lon":126.56}
{"t":1,"d":0.9,"w":18.6,"h":92}
```

- 1초에 한 줄이에요. 센서는 1초에 3번 오니, 그중 가장 깊은 값을 남겨요. (제안값)
- 앱이 꺼져도 잃는 건 최대 10초예요. 마지막 줄이 잘려도 앞줄은 읽혀요(시험해 봤어요).
- 스쿠버 42분이면 약 2,500줄, 100KB예요.
- 값이 끊긴 동안은 `d`를 비워요. 그래프에도 빈칸으로 보여요.
- 위치(`lat`, `lon`)는 수면에서 GPS가 잡혔을 때만 적어요. 입수·출수 지점과 이동 경로는 여기서 나와요.

워치에서는 SwiftData 대신 이 파일을 써요. 저장, 복구, 전송을 형식 하나로 끝낼 수 있어서예요. SwiftData는 iPhone에서 써요.

### iPhone (SwiftData)

| Dive | 타입 | 설명 |
|---|---|---|
| `id` | UUID, 중복 불가 | 같은 기록이 두 번 와도 하나로 남아요 |
| `mode` | snorkel, free, scuba | |
| `start`, `duration`, `maxDepth` | Date, 초, m | 목록을 빨리 그리려고 받을 때 계산해 둬요 |
| `place`, `note` | String | 장소는 자동으로 채우고 고칠 수 있어요 |
| `log` | Data | 워치 파일 그대로 |
| `photos` | [DivePhoto] | 고른 사진의 사본 |

잠수 횟수, 속도, 수온, 심박, 지도 경로는 저장하지 않고 `log`에서 계산해요. 값은 항상 m와 ℃로 두고, ft와 ℉는 화면에서만 바꿔요.

### 설정

`DivePlan` 하나예요. 모드, 수심 알림, 시간 알림, 단위, 건강 앱 저장 여부, 기본값(상승 9m/분, 안전정지 5m 3분, 휴식 2배, 비행 24시간)이 들어가요. 워치에는 마지막에 보낸 것만 전달돼요.

### 동기화 순서

1. 기록이 끝나면 워치가 파일을 보내요. 그때 앱이 잠들어 있었다면 다음에 켤 때 보내요.
2. iPhone이 저장해요. 이미 있는 기록이면 `log`만 바꾸고 메모, 사진, 장소는 그대로 둬요.
3. 저장에 성공했을 때만 "받았어요(id, 줄 수)"를 워치로 보내요.
4. 줄 수가 워치 파일과 같을 때만 워치가 파일을 지워요. 답이 없으면 앱을 켤 때 다시 보내요.

## 5. 판정 규칙

| 규칙 | 값 | 구분 |
|---|---|---|
| 기록 시작 | 센서가 물에 잠겼다고 알릴 때 | 요청 |
| 기록 끝 | 물 밖에서 10분. 모든 모드에 똑같이 적용. 다이브 시간은 마지막으로 물에서 나온 순간까지만 세요 | 스쿠버는 요청, 나머지는 제안값 |
| 잠수 1회 | 1m 아래로 5초 넘게 | 요청 |
| 수면 휴식 (프리다이빙) | 직전 잠수 시간의 2배. 끝나면 진동 | 요청 |
| 상승 경고 | 분당 9m 초과. 최근 10초 평균 | 10초는 제안값. 팔을 드는 동작에 울리지 않게 |
| 안전정지 | 10m보다 깊이 다녀온 뒤 6m 위로 오면 시작. 3~6m에 있는 동안만 3분을 세요 | 범위는 제안값 |
| 한계 접근 | 한계의 90%(5.4m, 36m) 또는 시스템 알림 중 빠른 쪽 | 90%는 제안값 |
| 읽을 수 없음 | 센서 오류, 한계 초과, 물속에서 3초 넘게 값 없음 | 요청. 수면에서는 값이 느려지는 게 정상이라 물속에서만 적용 |
| 비행 전 대기 | 24시간 | 요청. DAN 권고(한 번 12시간, 반복 18시간)보다 길어요 ([DAN][dan]) |

## 6. 화면 목록

### iPhone

| 화면 | 내용 (가장 큰 것부터) | 아래 고정 버튼 | 비었거나 안 될 때 |
|---|---|---|---|
| 첫 실행 1. 활동 | 스노클링, 프리다이빙, 스쿠버 | 워치 확인하기 | 6m 빌드에서는 건너뛰어요 |
| 첫 실행 2. 워치 | 워치 연결, 수심 센서 지원 여부 | 안전 안내 보기 | "워치에 앱을 먼저 설치해 주세요". 잴 수 있는 깊이는 권한을 받은 뒤 설정에 보여요 |
| 첫 실행 3. 안전 | "인증된 다이브 컴퓨터와 함께 쓰고, 혼자 들어가지 마세요." | 알겠어요, 계속하기 | |
| 첫 실행 4. 권한 | 워치에서 허용할 3가지: 수심, 위치, 건강 | 시작하기 | iPhone은 권한이 필요 없어요 |
| 홈 | "이번 달 3번 들어갔어요", 마지막 다이브 카드, 모드 선택 | (모드 이름) 준비하기 | "아직 기록이 없어요. 워치를 차고 물에 들어가 보세요." |
| 다이브 준비 (시트) | 수심 알림, 시간 알림 | 워치로 보내기 | 스쿠버는 버튼 위에 안전 문구 |
| 기록 목록 | 월별 묶음. 한 줄에 장소, 모드, 최대 수심, 시간 | 없음 | 홈과 같은 문구 |
| 기록 상세 | 최대 수심, 수심 그래프(훑으면 그 순간의 수심, 수온, 심박), 지도, 사진, 메모 | 없음 | 없는 항목은 숨겨요 |
| 설정 | 단위, 알림 기본값, 건강 앱, 내보내기, 안전 안내 | 없음 | |
| 내보내기 (시트) | CSV, UDDF | 파일 내보내기 | |
| NDL 켜기 (시트, 6단계 승인 뒤) | "48시간 안에 다른 기기나 앱으로 잠수했나요?" | 실험 기능 켜기 | "네"를 고르면 NDL을 숨겨요 |

### Apple Watch

잠수 화면은 크라운으로 위아래로 넘겨요. 한 화면에 값은 4개까지예요.

| 화면 | 값 |
|---|---|
| 첫 안내 (땅에서 한 번) | 안전 문구, 권한 3가지 |
| 준비 | 모드(크라운으로 변경), 한계 수심, 알림, "물에 들어가면 자동으로 시작해요". 스쿠버는 안전 문구도 |
| 잠수 1쪽 (공통) | **현재 수심**, 시간, 최대 수심, 수온 |
| 잠수 2쪽 스노클링 | 잠수 횟수, 총 시간, 입수 지점까지 거리와 방향 |
| 잠수 2쪽 프리다이빙 | 회차, 속도, 목표까지 남은 깊이, 심박 |
| 잠수 2쪽 스쿠버 | 상승 속도, 안전정지, 심박 |
| 수면 휴식 (프리다이빙) | 남은 휴식, 직전 수심, 직전 시간, 회차 |
| 알림과 경고 (전체 화면) | 글자 + 색 + 진동. "목표 수심이에요", "천천히 올라가세요", "한계에 가까워요", "수심을 읽을 수 없어요" |
| 요약 (스노클링, 프리다이빙) | 최대 수심, 시간, 횟수, 전송 상태 |
| 요약 (스쿠버) | 최대 수심, 시간, 수면 휴식, 비행 전 대기 |

## 7. API 확인 결과

### 확인해서 설계에 반영한 것

| 내용 | 설계 |
|---|---|
| 센서를 처음 만들 때 시스템이 권한 창을 자동으로 띄워요 ([문서][sub]) | 땅에서 버튼을 눌렀을 때만 만들어요. 잠수 중에는 터치가 꺼져 있어 권한 창이 뜰 수 없어요 |
| `maximumDepth`는 센서를 만든 뒤에만 읽을 수 있고 비어 있을 수 있어요 ([문서][maxd]) | 권한 전에는 `waterSubmersionAvailable`만 확인해요 |
| 앱을 켜면 30분 동안 맨 앞에 유지돼요. 수심 세션은 물 밖 10분, 또는 물 잠금 해제 때 끝나요 ([문서][sub]) | 땅에서 세션을 시작하지 않고, 물에 닿을 때 시작해요 |
| 앱이 세션을 열지 않으면 1m 아래에서 시스템이 열어 `handle(_:)`로 넘겨요. 앱이 비정상 종료된 뒤에도 돌려줄 수 있어요 ([문서][handle]) | 두 경로를 모두 받아요 |
| 물속에서 크라운과 동작 버튼은 그대로 동작해요 ([문서][action]) | 세로 페이지로 만들어 크라운만으로 넘겨요 |
| `StartDiveIntent`는 다이브 한 종류만 지원해요 ([문서][action]) | 동작 버튼은 마지막에 고른 모드로 시작해요 |
| Ultra는 다이브 중 수심과 수온을 건강 앱에 자동으로 남겨요 ([문서][hkdepth]) | 앱은 수심을 건강 앱에 따로 쓰지 않아요 |
| 진동이 울리는 동안 심박 수집이 멈춰요 ([문서][haptic]) | 안전 진동을 우선해요. 심박 그래프에 빈칸이 생길 수 있어요 |
| Easy Submersion은 iPhone을 Mac에 연결하고 Xcode의 Debug > Induce Device Conditions에서 켜요. 없으면 30cm 이상 깊이가 필요해요 ([문서][sub]) | 3단계에서 순서대로 안내할게요 |
| 장소 이름을 찾는 새 API는 iOS 26부터예요 ([문서][geo]) | iOS 18도 지원해야 해서 `CLGeocoder`를 써요. 지도와 장소 이름에는 인터넷이 필요해요 |

### 미확인

| 내용 | 지금 아는 것 | 확인 시점 |
|---|---|---|
| 심박 운동과 수심 세션이 동시에 되는지 | 두 배경 모드를 함께 켜는 건 [문서][bgmodes]가 허용해요. Ultra 2에서 함께 돌린다는 [개발자 글][wktag]도 있어요. 동시에 된다는 공식 문장은 못 찾았어요 | 3단계 첫 실기. 안 되면 심박을 꺼요 |
| 6m 권한만으로 "잠수 시 자동 실행" 목록에 뜨는지 | 문서는 뜬다고 하고, 개발자 글 3건은 안 뜬다고 해요 ([예][autolaunch]) | 3단계 실기 |
| 손목을 내려도 경고 진동이 울리는지 | 진동 문서는 앱이 활성 상태가 아니면 안 울린다고 하고, 세션 문서는 화면이 꺼져도 울린다고 해요 | 3단계 실기. **안전에 꼭 필요해요** |
| 물속에서 실수로 물 잠금을 풀면 세션을 바로 다시 열 수 있는지 | 풀면 세션이 끝난다는 것만 확인 | 3단계 실기 |
| Series 10 이상에서도 이 센서를 앱이 쓸 수 있는지 | 개발 문서는 Ultra에서만 된다고 하는데([문서][avail]), Apple 발표문은 Series 10의 Oceanic+가 수심을 보여준다고 해요([발표][s10]). 될 가능성이 높아요 | 모델명 대신 센서 지원 여부로 판단하니 코드는 그대로예요. 출시 전에 Series 10 이상 실기로 확인해요 |
| 한계를 넘으면 수심 값이 비는지, 한계 접근 알림이 몇 m에서 오는지 | 문서에 없음 | 상관없게 만들어요. 숫자를 직접 지우고, 90% 기준을 같이 써요 |
| 수압 값이 절대압인지, 수심 계산에 쓰는 물 밀도 | 문서에 없음 | NDL 전 (6단계) |
| NDL 비교에 쓸 공개 기준표 | 계수가 실린 자료(Baker, Understanding M-values)는 있어요. 비교할 한계 시간 표는 아직 못 정했어요 | 6단계 |
| UDDF 필수 항목 | 규격 원문을 아직 못 읽었어요 | 1단계 |
| 40m 신청서의 실제 문항, 개발용에도 EN 13319가 필요한지 | 로그인해야 보여요 | 가입 직후 |
| 6m 권한 앱을 App Store에 올릴 때 거절되는지 | 거절됐다는 글과 통과했다는 글이 모두 있어요 | 7단계 |

**꼭 알아 두세요.** 준비 없이 물에 들어가도 기록이 시작되는 건 앱을 켠 지 30분 안이거나, 자동 실행 앱으로 지정했을 때뿐이에요. 앱이 꺼져 있고 자동 실행도 안 되면 시작할 방법이 없어요. 수심 권한도 땅에서 미리 허용해 둬야 해요.

## 8. 디자인에서 확인한 것

- **파랑과 빨강 글자는 굵게, 또는 18pt 이상에만 써요.** 흰 배경 대비가 3.71:1이라 17pt 이하 보통 글씨 기준(4.5:1)에 못 미쳐요. 굵은 글씨 기준(3:1)은 넘어서 파란 버튼의 흰 글자는 괜찮아요. ([Apple 기준][a11y])
- **회색 면 위의 보조 글자는 `#4E5968`로 써요.** `#6B7684`는 회색 면에서 4.19:1이라 조금 모자라요.
- **다크 모드 색은 요청에 없어요.** 1단계 스크린샷으로 제안할게요.
- **탭 바와 시트는 iOS 기본을 써요.** iOS 26부터는 유리 재질로 보여요. iOS 27용으로 빌드하면 예전 모양으로 되돌릴 수 없어요. ([문서][compat])

## 9. 이름 후보

| 이름 | 뜻 | 좋은 점 | 걸리는 점 |
|---|---|---|---|
| **입수** (추천) | 물에 들어감 | 세 활동 모두 쓰는 말이에요. "입수하면 자동으로 기록돼요"가 앱의 핵심 동작과 같아요 | '손에 넣다'라는 뜻과 소리가 같아요 |
| 이퀄 | 이퀄라이징(귀 압력 맞추기) | 스쿠버와 프리다이버가 매번 하는 동작이고 짧아요 | 모르면 '같다'로 읽어요 |
| 프리폴 | 프리다이빙에서 힘을 빼고 가라앉는 구간 | 느낌이 좋아요 | 스노클링과 스쿠버에는 낯설어요 |
| 숨비 | 해녀가 물 위에서 내쉬는 숨 | 한국적이고 기억에 남아요 | 같은 이름의 해양 구조 드론 회사가 있어요 |

웹 검색으로는 네 이름을 쓰는 App Store 다이빙 앱이 나오지 않았어요. 상표와 App Store 이름 사용 가능 여부는 **미확인**이에요.

Bundle ID는 첫 빌드를 올린 뒤에 바꿀 수 없어요. 이름과 상관없이 `com.(내 계정).divelog`처럼 정하면 이름은 나중에 바꿔도 돼요. ([문서][bundle])

## 10. 정해 주실 것

따로 말씀이 없으면 추천대로 진행해요.

1. **이름**: `입수`를 추천해요. 표시 이름은 한 곳에만 둬서 나중에 쉽게 바꿔요.
2. **GitHub Actions**: 저장소에 자동 빌드 파일 하나를 추가해요. 1단계 빌드와 스크린샷에 필요해요.
3. **순서**: 5~7단계를 추가하고, 스노클링을 먼저 출시할 수 있게 만들어요.
4. **워치 저장**: SwiftData 대신 기록 파일을 써요 (4장).
5. **저장소**: 지금은 공개라 누구나 코드를 볼 수 있어요. 비공개로 바꾸면 무료 macOS 빌드가 한 달 약 190분으로 줄어요(GitHub 무료 계정 기준, [요금][ghbill]).

요청에 없어서 뺀 것: 수동 종료 버튼, 기록 삭제, 워치 안의 기록 목록, 시계 화면 위젯, 수심 센서가 없는 워치의 시간 기록.

[pla]: https://developer.apple.com/support/terms/apple-developer-program-license-agreement/
[cap]: https://developer.apple.com/help/account/reference/supported-capabilities-watchos/
[enroll]: https://developer.apple.com/help/account/membership/program-enrollment/
[forum]: https://developer.apple.com/forums/tags/core-motion
[gha]: https://docs.github.com/en/actions/reference/runners/github-hosted-runners
[ghbill]: https://docs.github.com/en/billing/concepts/product-billing/github-actions
[wcfile]: https://developer.apple.com/documentation/watchconnectivity/wcsession/transferfile(_:metadata:)
[review]: https://developer.apple.com/app-store/review/guidelines/
[dan]: https://dan.org/health-medicine/health-resource/health-safety-guidelines/guidelines-for-flying-after-diving/
[sub]: https://developer.apple.com/documentation/coremotion/accessing-submersion-data
[avail]: https://developer.apple.com/documentation/coremotion/cmwatersubmersionmanager/watersubmersionavailable
[s10]: https://www.apple.com/newsroom/2024/09/introducing-apple-watch-series-10/
[maxd]: https://developer.apple.com/documentation/coremotion/cmwatersubmersionmanager/maximumdepth
[handle]: https://developer.apple.com/documentation/watchkit/wkapplicationdelegate/handle(_:)-7kiwx
[action]: https://developer.apple.com/documentation/appintents/actionbuttonarticle
[hkdepth]: https://developer.apple.com/documentation/healthkit/hkquantitytypeidentifier/underwaterdepth
[haptic]: https://developer.apple.com/documentation/watchkit/wkinterfacedevice/play(_:)
[geo]: https://developer.apple.com/documentation/mapkit/mkreversegeocodingrequest
[bgmodes]: https://developer.apple.com/documentation/bundleresources/information-property-list/wkbackgroundmodes
[wktag]: https://developer.apple.com/forums/tags/watchkit
[autolaunch]: https://developer.apple.com/forums/thread/821201
[a11y]: https://developer.apple.com/design/human-interface-guidelines/accessibility
[compat]: https://developer.apple.com/documentation/bundleresources/information-property-list/uidesignrequirescompatibility
[bundle]: https://developer.apple.com/help/app-store-connect/reference/app-information/app-information/
