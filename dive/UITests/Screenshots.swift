import XCTest

/// 모든 화면을 열어 보고 사진을 남겨요.
final class Screenshots: XCTestCase {
    /// 사진 이름 앞에 붙는 말. 밝기와 글자 크기는 dive.yml이 시뮬레이터에 미리 맞춰 둬요.
    private let look = ProcessInfo.processInfo.environment["LOOK"] ?? "light"

    /// 처음 켠 앱에서 직접 쓰고, 고치고, 공기 기록을 넣고, 껐다 켜고, 지우기까지. 진짜 저장소를 써요.
    @MainActor func testWriteAndDelete() {
        _ = launch(["-sample"]) // 앞 시험이 바꾼 설정을 비워요.
        let app = launch([])
        for title in ["안전 안내 보기", "알겠어요, 계속하기", "시작하기"] { app.buttons[title].tap() }
        XCTAssertTrue(app.has("아직 기록이 없어요"))
        shot("\(look)-1-empty")

        app.buttons["기록 가져오기"].tap()
        app.card("직접 쓰기").tap()
        app.type("범섬", into: "장소")
        app.type("16", into: "최대 수심")
        app.type("40", into: "시간")
        shot("\(look)-2-new")
        app.buttons["기록 저장하기"].tap()
        XCTAssertTrue(app.has("1깡"))

        app.card("마지막 다이브").tap()
        app.buttons["기록 고치기"].tap()
        app.type(XCUIKeyboardKey.delete.rawValue + XCUIKeyboardKey.delete.rawValue + "18", into: "최대 수심")
        app.buttons["기록 저장하기"].tap()
        XCTAssertTrue(app.has("18.0m"))

        app.buttons["공기 기록 넣기"].tap()
        app.type("20", into: "시작 압력")
        // 글자 칸이 아니라 회색 면의 이름을 눌러도 쓸 수 있어야 해요.
        app.staticTexts["끝 압력"].tap()
        app.typeText("60")
        XCTAssertTrue(app.has("끝 압력은 시작 압력보다 작아야 해요."))
        XCTAssertFalse(app.buttons["공기 기록 저장하기"].isEnabled)
        app.type("0", into: "시작 압력")
        app.type("12", into: "평균 수심")
        // (200 - 60) × 11.1 ÷ 40 ÷ 2.2
        XCTAssertTrue(app.has("호흡량 분당 17.7L로 저장하기"))
        shot("\(look)-3-air")
        app.buttons["호흡량 분당 17.7L로 저장하기"].tap()
        XCTAssertTrue(app.has("200bar → 60bar"))
        shot("\(look)-4-detail")

        app.type("2", into: "장소 이름")
        XCUIDevice.shared.press(.home)
        // 느린 서버에서는 뒤로 물러난 앱이 벌써 잠들어 있기도 해요. 꺼져 있으면 앱이 죽은 거예요.
        let away = [XCUIApplication.State.runningBackground, .runningBackgroundSuspended]
        // sleep으로 기다리면 그동안 state가 바뀌지 않아요.
        for _ in 0..<30 where !away.contains(app.state) { _ = app.wait(for: .runningBackground, timeout: 2) }
        XCTAssertTrue(away.contains(app.state), "\(app.state)")
        sleep(2) // 앱을 나갈 때 시작한 저장이 끝날 시간
        app.terminate()
        app.launch()
        shot("\(look)-5-again")
        XCTAssertTrue(app.has("1깡"))
        XCTAssertTrue(app.has("분당 17.7L"))
        XCTAssertTrue(app.has("범섬2"))

        app.card("최근 호흡량").tap()
        XCTAssertTrue(app.has("비교할 기록이 두 개가 되면"))
        // 이 화면을 홈에 열어 둔 채로 기록 탭에서 지워요.
        app.tabBars.buttons["기록"].tap()
        app.card("18.0m").swipeLeft()
        app.buttons["지우기"].tap()
        shot("\(look)-6-delete")
        app.buttons["기록 지우기"].tap()
        XCTAssertTrue(app.has("아직 기록이 없어요"))
        app.tabBars.buttons["홈"].tap()
        XCTAssertTrue(app.buttons["기록 가져오기"].waitForExistence(timeout: 60))
    }

    /// 가짜 기록 20개로 켜서 모든 화면을 둘러봐요.
    @MainActor func testEveryScreen() {
        let app = launch(["-sample"])
        shot("\(look)-01-activity")
        app.buttons["안전 안내 보기"].tap()
        shot("\(look)-02-safety")
        app.buttons["알겠어요, 계속하기"].tap()
        shot("\(look)-03-sources")
        app.buttons["시작하기"].tap()

        XCTAssertTrue(app.has("12깡"))
        shot("\(look)-04-home-scuba")
        app.swipeUp()
        shot("\(look)-05-home-scuba-more")
        app.swipeDown()

        app.card("최근 호흡량").tap()
        XCTAssertTrue(app.has("그 전 5깡보다"))
        shot("\(look)-06-air")
        app.segmentedControls.buttons["수온"].tap()
        XCTAssertTrue(app.has("물이 찰수록"))
        shot("\(look)-07-air-temperature")
        app.swipeUp()
        shot("\(look)-08-air-more")
        app.back()

        app.swipeUp()
        app.card("가장 많이 간 곳").tap()
        // 문섬 옆의 섬 두 곳은 멀리서 보면 한 점으로 묶여요
        XCTAssertTrue(app.has("문섬 외 2곳 7깡"))
        sleep(8) // 지도 조각을 받는 시간
        shot("\(look)-09-places")
        app.back()

        app.swipeDown()
        app.segmentedControls.buttons["프리다이빙"].tap()
        shot("\(look)-10-home-free")
        app.card("내 최고 수심").tap()
        XCTAssertTrue(app.has("장소별 최고"))
        shot("\(look)-11-free")
        app.segmentedControls.buttons["시간"].tap()
        shot("\(look)-12-free-time")
        app.back()
        app.swipeDown()
        app.segmentedControls.buttons["스노클링"].tap()
        shot("\(look)-13-home-snorkel")
        app.card("마지막 다이브").tap()
        XCTAssertTrue(app.has("최대 수심"))
        app.swipeUp()
        XCTAssertTrue(app.has("잠수 횟수"))
        shot("\(look)-13b-detail-snorkel")
        app.back()

        app.buttons["기록 가져오기"].tap()
        XCTAssertTrue(app.has("어디서 가져올까요?"))
        shot("\(look)-14-add")
        // 시트 바깥을 누르면 닫혀요. 쓸어내리기는 시트 위에서 시작하지 않을 때가 있어요.
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.3)).tap()
        XCTAssertTrue(app.staticTexts["어디서 가져올까요?"].waitForNonExistence(timeout: 60))

        app.tabBars.buttons["기록"].tap()
        shot("\(look)-15-list")
        app.card("22.4m").tap()
        XCTAssertTrue(app.has("번 잠수했어요"))
        shot("\(look)-16-detail-free")
        app.swipeUp()
        shot("\(look)-17-detail-free-more")
        app.back()

        app.card("24.7m").tap()
        let hint = app.staticTexts["그래프를 훑으면 그 순간이 보여요"]
        let from = hint.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: 90, dy: 130))
        from.press(forDuration: 0.5, thenDragTo: from.withOffset(CGVector(dx: 100, dy: 0)))
        XCTAssertTrue(app.has("심박 "))
        shot("\(look)-18-detail-scuba")
        app.swipeUp()
        XCTAssertTrue(app.has("보다 빨랐어요"))
        shot("\(look)-19-detail-scuba-more")
        app.swipeUp()
        shot("\(look)-20-detail-scuba-end")
        app.back()

        app.tabBars.buttons["설정"].tap()
        shot("\(look)-21-settings")
        app.segmentedControls.buttons["ft · ℉ · psi"].tap()
        app.tabBars.buttons["기록"].tap()
        app.card("81ft").tap()
        app.card("공기 기록 고치기").tap()
        XCTAssertTrue(app.has("cu ft로 저장하기"))
        shot("\(look)-22-air-form")
        app.buttons.matching(NSPredicate(format: "label ENDSWITH '로 저장하기'")).firstMatch.tap()
        app.back()
        app.tabBars.buttons["홈"].tap()
        app.buttons["기록 가져오기"].tap()
        app.card("직접 쓰기").tap()
        XCTAssertTrue(app.has("다이브를 적어 주세요"))
        shot("\(look)-23-write-form")
    }

    @MainActor private func launch(_ arguments: [String]) -> XCUIApplication {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = arguments + ["-AppleLanguages", "(ko)", "-AppleLocale", "ko_KR"]
        app.launch()
        return app
    }

    @MainActor private func shot(_ name: String) {
        Thread.sleep(forTimeInterval: 0.7) // 화면이 넘어가는 중에 찍히지 않게
        let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}

@MainActor private extension XCUIApplication {
    /// 이 글자가 들어간 버튼(카드나 목록 한 줄). 없거나 탭 막대에 가리면 내려가며 찾아요.
    func card(_ text: String) -> XCUIElement {
        let found = buttons.matching(NSPredicate(format: "label CONTAINS %@", text)).firstMatch
        for _ in 0..<8 where !found.exists || found.frame.midY > frame.maxY - 90 { swipeUp(velocity: .slow) }
        return found
    }

    /// 서버의 시뮬레이터는 가끔 1분 가까이 멈춰서 넉넉히 기다려요.
    func has(_ text: String) -> Bool {
        descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", text)).firstMatch.waitForExistence(timeout: 60)
    }

    func type(_ text: String, into label: String) {
        let field = textFields[label]
        // 저장 버튼에 가려지면 사람처럼 양식 위를 끌어 올려서 눌러요. swipeUp은 저장 버튼 위에서 시작해서 안 움직여요.
        let save = buttons.matching(NSPredicate(format: "label ENDSWITH '저장하기'")).firstMatch
        for _ in 0..<3 where save.exists && field.frame.maxY > save.frame.minY - 12 {
            let start = coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: frame.midX, dy: save.frame.minY - 20))
            start.press(forDuration: 0.05, thenDragTo: start.withOffset(CGVector(dx: 0, dy: -150)), withVelocity: .slow, thenHoldForDuration: 0.2)
        }
        field.tap()
        // 서버의 시뮬레이터가 멈칫하면 탭이 씹힐 때가 있어요. 키보드가 안 뜨면 사람처럼 한 번 더 눌러요.
        if !keyboards.firstMatch.waitForExistence(timeout: 10) { field.tap() }
        field.typeText(text)
    }

    func back() { navigationBars.buttons.firstMatch.tap() }
}
