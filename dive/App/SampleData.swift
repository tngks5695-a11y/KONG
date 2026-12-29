#if DEBUG
import Foundation
import SwiftData

/// 시뮬레이터에서 `-sample`로 켰을 때만 넣는 가짜 기록 20개 (스쿠버 12, 프리다이빙 5, 스노클링 3)
enum SampleData {
    private typealias Spot = (name: String, latitude: Double, longitude: Double)

    private static let munseom: Spot = ("문섬", 33.2262, 126.5672)
    private static let beomseom: Spot = ("범섬", 33.2196, 126.5150)
    private static let seopseom: Spot = ("섶섬", 33.2302, 126.5990)
    private static let namae: Spot = ("양양 남애", 37.9450, 128.7920)
    private static let moalboal: Spot = ("모알보알", 9.9480, 123.3650)
    private static let hamdeok: Spot = ("함덕", 33.5445, 126.6690)

    static func insert(into context: ModelContext) {
        var random = Random()
        // 며칠 전, 시각, 장소, 최대 수심, 분, 수온, 분당 호흡량(nil이면 압력을 안 적은 다이브)
        let scuba: [(Int, Int, Spot, Double, Double, Double, Double?)] = [
            (289, 10, namae, 18.9, 32, 9.1, 20.9),
            (289, 13, namae, 16.4, 34, 9.4, 20.1),
            (240, 10, munseom, 17.8, 38, 15.8, 19.0),
            (240, 13, munseom, 21.5, 36, 15.6, 19.4),
            (186, 9, moalboal, 17.2, 47, 28.8, 16.6),
            (186, 13, moalboal, 22.3, 43, 28.6, 17.0),
            (185, 9, moalboal, 14.1, 52, 29.0, 15.9),
            (94, 10, seopseom, 21.7, 42, 25.2, 16.3),
            (63, 10, munseom, 24.1, 41, 23.4, 15.8),
            (62, 10, beomseom, 19.6, 44, 23.1, 15.2),
            (9, 10, munseom, 18.2, 42, 17.2, nil),
            (8, 10, munseom, 20.4, 44, 17.1, 15.6),
        ]
        for (index, (days, hour, spot, depth, minutes, water, air)) in scuba.enumerated() {
            let dive = add(.scuba, days, hour, spot, scubaProfile(depth, minutes, water, fast: index == 8, &random), context)
            guard let air, let average = dive.averageDepth else { continue }
            dive.tankLiters = 11.1
            dive.tankStart = 210
            dive.tankEnd = (210 - air * minutes * (average / 10 + 1) / 11.1).rounded()
            if index == 11 { dive.note = "조류가 약해서 편했어요. 연산호 옆에서 자리돔 떼를 봤어요." }
        }

        let free: [(Int, Spot, [Double], Double)] = [
            (232, munseom, [8, 10.2, 11.8, 12.6], 16.4),
            (184, moalboal, [10, 13.1, 15.4, 16.2, 14.8], 28.9),
            (100, seopseom, [10.4, 14.2, 17.8, 18.1, 15.5], 25.4),
            (57, munseom, [10, 15.3, 18.9, 20.6, 17.2], 23.0),
            (15, munseom, [10.8, 15.9, 19.7, 22.4, 18.3, 14.1], 18.2),
        ]
        for (index, (days, spot, depths, water)) in free.enumerated() {
            add(.free, days, 14, spot, freeProfile(depths, hold: 28 + Double(index) * 8, water, &random), context)
        }

        for (days, spot, minutes, water) in [(187, moalboal, 52.0, 29.1), (129, hamdeok, 40.0, 26.2), (128, hamdeok, 35.0, 26.5)] {
            add(.snorkel, days, 11, spot, snorkelProfile(minutes, water, &random), context)
        }
    }

    @discardableResult
    private static func add(_ mode: Mode, _ days: Int, _ hour: Int, _ spot: Spot, _ samples: [Sample], _ context: ModelContext) -> Dive {
        let calendar = Calendar.current
        let day = calendar.date(byAdding: .day, value: -days, to: calendar.startOfDay(for: .now)) ?? .now
        let dive = Dive(
            mode: mode,
            start: day.addingTimeInterval(Double(hour) * 3600),
            duration: samples.last?.t ?? 0,
            maxDepth: samples.compactMap(\.d).max() ?? 0,
            place: spot.name
        )
        dive.latitude = spot.latitude
        dive.longitude = spot.longitude
        dive.averageDepth = samples.averageDepth
        dive.temperature = samples.compactMap(\.w).min()
        if mode == .free { dive.longest = samples.plunges.map(\.duration).max() }
        dive.log = try? JSONEncoder().encode(samples)
        context.insert(dive)
        return dive
    }

    /// 분당 18m로 내려가 조금씩 얕아지다가 분당 6m로 올라와 5m에서 200초 멈춰요. `fast`면 분당 15m로 올라와요.
    private static func scubaProfile(_ depth: Double, _ minutes: Double, _ water: Double, fast: Bool, _ random: inout Random) -> [Sample] {
        let end = minutes * 60
        let leave = end - 300 - (depth * 0.7 - 5) / (fast ? 15 : 6) * 60
        return samples([
            (0, 0), (depth / 18 * 60, depth * 0.96), (end * 0.3, depth), (end * 0.55, depth * 0.8), (leave, depth * 0.7),
            (end - 300, 5), (end - 100, 5), (end, 0),
        ], every: 5, water: water, wobble: 0.25, heart: 88, &random)
    }

    /// 초당 1m로 오르내리고 바닥에서 버텨요. 휴식은 2~3배인데 세 번째 앞에서만 1.6배로 짧아요.
    private static func freeProfile(_ depths: [Double], hold: Double, _ water: Double, _ random: inout Random) -> [Sample] {
        var corners: [(Double, Double)] = [(0, 0), (60, 0)]
        var time = 60.0
        for (index, depth) in depths.enumerated() {
            let stay = hold * depth / (depths.max() ?? depth)
            corners += [(time + depth, depth), (time + depth + stay, depth * 0.97), (time + depth * 2 + stay, 0)]
            time += depth * 2 + stay
            time += (depth * 2 + stay) * (index == 1 ? 1.6 : 2.2 + Double(index) * 0.2)
            corners.append((time, 0))
        }
        return samples(corners, every: 1, water: water, wobble: 0.05, heart: 76, &random)
    }

    /// 2분쯤마다 2~4m로 잠깐 들어갔다 와요.
    private static func snorkelProfile(_ minutes: Double, _ water: Double, _ random: inout Random) -> [Sample] {
        var corners: [(Double, Double)] = [(0, 0)]
        for start in stride(from: 90.0, to: minutes * 60 - 60, by: 130) {
            let depth = Double.random(in: 1.8...3.9, using: &random)
            corners += [(start, 0.2), (start + 6, depth), (start + 14, depth), (start + 20, 0.2)]
        }
        return samples(corners + [(minutes * 60, 0)], every: 2, water: water, wobble: 0.05, heart: 96, &random)
    }

    /// 꼭짓점을 잇고 조금씩 흔들어서 진짜 기록처럼 만들어요.
    private static func samples(
        _ corners: [(Double, Double)], every step: Double, water: Double, wobble: Double, heart: Double, _ random: inout Random
    ) -> [Sample] {
        var result: [Sample] = [], leg = 0, drift = 0.0, beat = heart
        for t in stride(from: 0, through: corners.last?.0 ?? 0, by: step) {
            while leg + 2 < corners.count, corners[leg + 1].0 <= t { leg += 1 }
            let (a, b) = (corners[leg], corners[leg + 1])
            let line = a.1 + (b.1 - a.1) * (t - a.0) / (b.0 - a.0)
            drift = drift * 0.9 + Double.random(in: -wobble...wobble, using: &random)
            beat = beat * 0.95 + (heart - line * 0.4) * 0.05 + Double.random(in: -1.5...1.5, using: &random)
            let depth = line < 0.5 ? line : max(0, line + drift)
            result.append(Sample(
                t: t,
                d: (depth * 10).rounded() / 10,
                w: ((water + max(0, 12 - line) * 0.05) * 10).rounded() / 10,
                h: beat.rounded()
            ))
        }
        return result
    }

    /// 켤 때마다 같은 기록이 나오게 하는 난수
    private struct Random: RandomNumberGenerator {
        private var state: UInt64 = 7

        mutating func next() -> UInt64 {
            state = state &* 6364136223846793005 &+ 1442695040888963407
            return state ^ (state >> 31)
        }
    }
}
#endif
