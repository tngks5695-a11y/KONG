# 40m 수심 권한 신청서에 쓸 설명

권한 이름은 `com.apple.developer.submerged-depth-and-pressure`예요.

## 신청하는 법

1. Apple Developer Program에 가입해요 (연 99달러).
2. 워치 앱의 App ID를 등록해요. 권한은 App ID마다 신청해요.
3. Certificates, Identifiers & Profiles → Identifiers → 등록한 App ID → **Capability Requests** 탭 → Request를 눌러요. Account Holder만 할 수 있어요. ([절차](https://developer.apple.com/help/account/capabilities/capability-requests/))

신청서 문항은 로그인해야 보여서 **미확인**이에요. 그래서 문항별이 아니라 주제별로 썼어요. 실제 문항에 맞춰 옮겨 붙이세요.

## 보내기 전에

- `[ ]` 빈칸을 채워요. 다이빙 자격과 경력은 사실만 적어요.
- 이 저장소는 공개예요. 이름, 연락처, 자격 번호는 여기 말고 신청서에만 적어요.
- 앱은 아직 만드는 중이라 영어 본문도 "will"로 썼어요. 신청할 때 끝난 항목은 고쳐요.
- 6번의 "1 m, the accuracy Apple states"는 검색 결과로만 봤어요. 보내기 전에 Apple의 Ultra 2 사양 페이지에서 확인해요.
- 7번의 선택 문장은 비용이 드는 약속이에요. 정말 할 때만 남겨요.

## 영어 본문

**1. Summary**

[App name] is a dive log and depth display app for Apple Watch Ultra with an iPhone companion app. During snorkeling, freediving, and recreational scuba diving, the watch will show current depth, dive time, maximum depth, and water temperature. After the dive, the iPhone app will show the depth profile, a map, photos, and notes. We are requesting the entitlement for development.

**2. Why 6 meters is not enough**

- Freediving: recreational freedivers regularly go deeper than 6 m. With the shallow limit, the depth reading disappears before the deepest part of the dive, so depth alerts, descent and ascent speed, and the dive log cannot work.
- Scuba: ascent-rate and maximum-depth warnings are needed across the full recreational range. The Program License Agreement also does not allow the Shallow Depth & Pressure feature in a scuba-diving app, so we need the full entitlement.

**3. Intended range and scope**

Recreational use from 0 to 40 m. The app will not support planned decompression, mixed gases, rebreathers, or technical diving.

**4. How we will use the data**

- Depth, water temperature, and submersion state from CMWaterSubmersionManager will be shown live on the watch and saved to the watch every 10 seconds.
- Dive records will stay on the user's own devices. We have no server, no accounts, no advertising, and no analytics.
- Every measurement will work without an iPhone nearby.

**5. Safety behavior**

- The app is not a certified dive computer and will say so on first launch and before every scuba dive: "Use this together with a certified dive computer, and never dive alone."
- The app will warn the diver at 90% of the maximum depth, or when the system reports approachingMaxDepth, whichever comes first.
- If the sensor reports an error, the diver passes the maximum depth, or no measurement arrives for more than 3 seconds underwater, the app will remove the last number, show "Can't read depth," and play a haptic alert. It will never keep an old depth on screen.
- The app will warn when the ascent is faster than 9 m per minute and will offer a 3-minute safety stop timer at 5 m.
- Coming close to the surface will not end a scuba dive. The dive will end only after 10 minutes out of the water.
- No sign-in, purchase, update, or permission screen will appear during a dive.
- Every underwater screen will work with the Digital Crown alone. Every warning will use color, text, and haptics together.
- An experimental no-decompression limit display (Bühlmann ZHL-16C) is planned for later. It will be off by default and will stay out of the interface until we have checked its results against published ZHL-16C reference values.

**6. Test plan**

1. Automated tests with simulated dives: a 40-minute snorkel, six freedives to 15 m, a 42-minute scuba dive to 18 m, a rapid ascent, a sensor dropout, and a dive past the depth limit.
2. Shallow-water snorkeling tests on Apple Watch Ultra 2 with the Shallow Depth and Pressure entitlement.
3. With this entitlement: supervised tests at [pressure chamber or dive center], comparing the app with a certified dive computer ([model]) at 5, 10, 18, 30, and 40 m. We will treat any difference larger than 1 m, the accuracy Apple states for the depth gauge, as a failure to investigate before further diving.

**7. Certification status**

We do not hold EN 13319 certification today. Please tell us whether it is required for the development entitlement or only for distribution.
[Optional: We will arrange independent EN 13319 testing before we request the distribution entitlement.]

**8. About the developer**

[Individual developer or company name]. [Diving certifications and experience.] [Software development experience.]

## 한국어 요약

| 번호 | 적은 내용 |
|---|---|
| 1 | 수심을 보여주고 기록하는 앱이에요. 개발용 권한을 신청해요 |
| 2 | 프리다이빙은 6m를 넘고, 스쿠버는 라이선스 때문에 6m 권한을 쓸 수 없어요 |
| 3 | 0~40m 레저 다이빙만 다뤄요. 감압 계획과 혼합기체는 지원하지 않아요 |
| 4 | 기록은 기기 안에만 저장해요. 서버, 계정, 광고가 없어요 |
| 5 | 요청하신 안전 규칙을 그대로 옮겼어요. NDL은 검증 전까지 화면에 넣지 않는다고 적었어요 |
| 6 | 가짜 다이브 → 얕은 물 → 인증된 다이브 컴퓨터와 비교 순서로 시험해요 |
| 7 | EN 13319 인증이 없다고 솔직하게 적고, 개발용에도 필요한지 물어요 |
| 8 | 개발자 소개는 직접 채워요 |
