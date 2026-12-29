/// 잠수 기록 한 점. 값이 끊긴 순간은 nil이에요.
struct Sample: Codable, Hashable {
    /// 시작부터 지난 초
    var t: Double
    /// 수심(m)
    var d: Double?
    /// 수온(℃)
    var w: Double?
    /// 심박(회/분)
    var h: Double?
}

/// 숨을 참고 들어갔다 나온 한 번
struct Plunge: Hashable {
    /// 1m를 지난 순간(초)과 1m 아래에 있던 시간(초)
    var start: Double
    var duration: Double
    var depth: Double
    /// 하강·상승 속도(m/초). 바닥에 머문 시간이 섞이지 않게 가장 깊은 곳의 90%까지만 재요.
    var down: Double?
    var up: Double?
    /// 앞 잠수가 끝난 뒤 쉰 시간이 앞 잠수 시간의 몇 배인지. 첫 잠수는 nil
    var restRatio: Double?
}

extension [Sample] {
    /// 시간으로 가중한 평균 수심. 끊긴 구간은 빼요.
    var averageDepth: Double? {
        var area = 0.0, time = 0.0
        for (a, b) in zip(self, dropFirst()) {
            guard let x = a.d, let y = b.d, b.t > a.t else { continue }
            area += (x + y) / 2 * (b.t - a.t)
            time += b.t - a.t
        }
        return time > 0 ? area / time : nil
    }

    /// 가장 빠른 상승 속도(m/분). 팔을 드는 동작에 튀지 않게 10초 넘는 구간의 평균으로 봐요.
    var fastestAscent: Double {
        var best = 0.0, i = 0
        for j in indices {
            while i + 1 < j, self[j].t - self[i + 1].t >= 10 { i += 1 }
            let time = self[j].t - self[i].t
            guard time >= 10, let from = self[i].d, let to = self[j].d else { continue }
            best = Swift.max(best, (from - to) / time * 60)
        }
        return best
    }

    /// 10m보다 깊이 다녀온 뒤 3~6m에 머문 초. 다시 10m 아래로 가면 처음부터 세요.
    var safetyStop: Double {
        var deep = false, seconds = 0.0
        for (a, b) in zip(self, dropFirst()) {
            guard let x = a.d, let y = b.d else { continue }
            if x > 10 { deep = true; seconds = 0 }
            if deep, (3...6).contains(x), (3...6).contains(y) { seconds += b.t - a.t }
        }
        return seconds
    }

    /// 1m 아래로 5초 넘게 들어간 구간마다 한 번으로 세요.
    var plunges: [Plunge] {
        var result: [Plunge] = []
        var run: [(t: Double, d: Double)] = []

        func speed(_ point: (t: Double, d: Double), _ surface: Double) -> Double? {
            point.t == surface ? nil : (point.d - 1) / abs(point.t - surface)
        }

        func finish(at end: Double) {
            defer { run = [] }
            guard let first = run.first, let depth = run.map(\.d).max(), end - first.t > 5 else { return }
            let deep = run.filter { $0.d >= depth * 0.9 }
            result.append(Plunge(
                start: first.t, duration: end - first.t, depth: depth,
                down: speed(deep[0], first.t), up: speed(deep[deep.count - 1], end),
                restRatio: result.last.map { (first.t - $0.start - $0.duration) / $0.duration }
            ))
        }

        for sample in self {
            guard let depth = sample.d else { continue }
            if depth > 1 { run.append((sample.t, depth)) } else { finish(at: sample.t) }
        }
        if let last = run.last { finish(at: last.t) }
        return result
    }
}
