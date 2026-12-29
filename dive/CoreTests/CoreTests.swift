import Testing
@testable import Core

func near(_ a: Double?, _ b: Double, _ tolerance: Double = 0.01) -> Bool { a.map { abs($0 - b) <= tolerance } ?? false }

/// (초, 수심) 꼭짓점 사이를 1초 간격으로 채운 기록
func dive(_ corners: (Double, Double)...) -> [Sample] {
    var samples: [Sample] = []
    for (a, b) in zip(corners, corners.dropFirst()) {
        for t in stride(from: a.0, to: b.0, by: 1) {
            samples.append(Sample(t: t, d: a.1 + (b.1 - a.1) * (t - a.0) / (b.0 - a.0)))
        }
    }
    return samples + [Sample(t: corners.last!.0, d: corners.last!.1)]
}

@Test func airMatchesPublishedExamples() {
    // DAN: 수심 10m에서 10분 동안 40bar, 11L 탱크 → 22L/분
    #expect(near(Tank(liters: 11, start: 200, end: 160).perMinute(minutes: 10, averageDepth: 10), 22))
    // Divernet: 12L 탱크로 140bar, 평균 2.2ata, 45분 → 약 17L/분
    #expect(near(Tank(liters: 12, start: 200, end: 60).perMinute(minutes: 45, averageDepth: 12), 17, 0.05))
}

@Test func airNeedsUsableNumbers() {
    #expect(Tank(liters: 11.1, start: 60, end: 200).perMinute(minutes: 40, averageDepth: 12) == nil)
    #expect(Tank(liters: 0, start: 200, end: 60).perMinute(minutes: 40, averageDepth: 12) == nil)
    #expect(Tank(liters: 11.1, start: 200, end: 60).perMinute(minutes: 0, averageDepth: 12) == nil)
}

@Test func recentChangeComparesEqualGroups() throws {
    let ten = try #require(recentChange([18, 18, 18, 18, 18, 15, 15, 15, 15, 15]))
    #expect(ten.average == 15)
    #expect(ten.change == -3)
    let seven = try #require(recentChange([18, 18, 15, 15, 15, 15, 15]))
    #expect(seven.average == 15)
    #expect(seven.change == nil)
    #expect(recentChange([]) == nil)
}

@Test func slopeIgnoresWeakOrShortData() {
    let line = (0..<8).map { (x: Double($0), y: 20 - 0.5 * Double($0)) }
    #expect(near(slope(line), -0.5))
    #expect(slope(Array(line.dropLast())) == nil)
    #expect(slope((0..<8).map { (x: Double($0), y: $0 % 2 == 0 ? 10 : 20) }) == nil)
    #expect(slope(Array(repeating: (x: 5, y: 10), count: 9)) == nil)
}

@Test func averageDepthSkipsGaps() {
    // 0→20m→0 삼각형의 평균은 10m
    #expect(near(dive((0, 0), (60, 20), (120, 0)).averageDepth, 10))
    // 10m에서 100초, 끊김, 10m에서 100초
    let gap = dive((0, 10), (100, 10)) + [Sample(t: 101)] + dive((500, 10), (600, 10))
    #expect(near(gap.averageDepth, 10))
    #expect([Sample]().averageDepth == nil)
}

@Test func ascentUsesTenSecondAverage() {
    // 18m에서 9m/분으로 올라옴
    #expect(near(dive((0, 18), (120, 0)).fastestAscent, 9))
    // 2초 만에 1m 튀었다 돌아오면 10초 평균으로 6m/분
    #expect(near(dive((0, 18), (60, 18), (62, 17), (64, 18), (120, 18)).fastestAscent, 6))
    // 30초 간격으로 드문 기록도 계산해요
    #expect(near([Sample(t: 0, d: 18), Sample(t: 30, d: 12)].fastestAscent, 12))
}

@Test func safetyStopCountsOnlyAfterDeepPart() {
    // 6→5m 9초 + 5m 200초 + 5→3m 16초
    #expect(near(dive((0, 0), (60, 18), (600, 18), (720, 5), (920, 5), (960, 0)).safetyStop, 225, 1))
    #expect(dive((0, 0), (60, 5), (600, 5), (660, 0)).safetyStop == 0)
    // 멈춘 뒤 다시 깊이 가면 앞의 정지는 버려요
    #expect(dive((0, 18), (60, 5), (260, 5), (320, 18), (400, 18), (460, 0)).safetyStop < 30)
}

@Test func plungesFollowOneMeterFiveSeconds() {
    let session = dive((0, 0), (10, 0), (25, 15), (40, 0), (100, 0), (103, 3), (106, 0), (130, 0), (150, 20), (170, 0), (200, 0))
    let found = session.plunges
    // 가운데 3m는 1m 아래에 5초가 안 돼서 빠져요
    #expect(found.count == 2)
    #expect(near(found.first?.depth, 15))
    #expect(near(found.first?.duration, 28, 1))
    #expect(found.first?.restRatio == nil)
    #expect(near(found.last?.restRatio, 92.0 / 28, 0.3))
}

@Test func plungeSpeedLeavesOutBottomTime() {
    // 초당 1m로 내려가 30초 버티고 초당 0.5m로 올라와요
    let found = dive((0, 0), (20, 20), (50, 19.8), (90, 0), (100, 0)).plunges
    #expect(near(found.first?.down, 1, 0.1))
    #expect(near(found.first?.up, 0.5, 0.05))
}

@Test func plungeOpenAtTheEndStillCounts() {
    #expect(dive((0, 0), (20, 10), (40, 10)).plunges.count == 1)
}
