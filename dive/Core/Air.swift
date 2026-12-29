/// 탱크 하나로 쓴 공기.
/// shortcut: 다이브마다 탱크 하나만, 더블이나 감압 탱크를 쓰는 사람이 생기면 목록으로 바꾸기
struct Tank: Hashable {
    /// 탱크 물 부피(L). 알루미늄 80은 11.1
    var liters: Double
    /// 시작·끝 압력(bar)
    var start: Double
    var end: Double

    /// 분당 호흡량(L/분) = 쓴 공기 ÷ 시간 ÷ 평균 수압. DAN 'Estimating Your Air Consumption'의 RMV와 같은 식.
    /// 수면 기준으로 바꾼 값이라 수심이 다른 다이브끼리 비교할 수 있어요.
    func perMinute(minutes: Double, averageDepth: Double) -> Double? {
        guard liters > 0, end >= 0, start > end, minutes > 0, averageDepth >= 0 else { return nil }
        return (start - end) * liters / minutes / (averageDepth / 10 + 1)
    }
}

/// 최근 `count`개의 평균과, 바로 앞 `count`개보다 달라진 양. 앞이 모자라면 비교하지 않아요.
func recentChange(_ values: [Double], count: Int = 5) -> (average: Double, change: Double?)? {
    guard !values.isEmpty else { return nil }
    let recent = values.suffix(count)
    let before = values.dropLast(recent.count).suffix(count)
    let average = recent.reduce(0, +) / Double(recent.count)
    guard before.count == count else { return (average, nil) }
    return (average, average - before.reduce(0, +) / Double(count))
}

/// x가 1 커질 때 y가 달라지는 양(최소제곱 직선의 기울기).
/// 기록이 8개보다 적거나 상관이 약하면(|r| < 0.5) 우연일 수 있어서 nil이에요.
func slope(_ points: [(x: Double, y: Double)]) -> Double? {
    guard points.count >= 8 else { return nil }
    let n = Double(points.count)
    let mx = points.reduce(0) { $0 + $1.x } / n
    let my = points.reduce(0) { $0 + $1.y } / n
    let xx = points.reduce(0) { $0 + ($1.x - mx) * ($1.x - mx) }
    let yy = points.reduce(0) { $0 + ($1.y - my) * ($1.y - my) }
    let xy = points.reduce(0) { $0 + ($1.x - mx) * ($1.y - my) }
    guard xx > 0, yy > 0, xy * xy / (xx * yy) >= 0.25 else { return nil }
    return xy / xx
}
