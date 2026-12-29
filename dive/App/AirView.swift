import SwiftUI

/// 스쿠버 호흡량 분석
struct AirView: View {
    /// 오래된 순
    let dives: [Dive]
    @Environment(\.units) private var units
    @State private var axis = Axis.order
    @State private var picked: UUID?

    private enum Axis: String, CaseIterable {
        case order = "순서", temperature = "수온", depth = "수심"
    }

    var body: some View {
        let measured = dives.filter { $0.air != nil }
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let recent = recentChange(measured.compactMap(\.air)) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("최근 \(min(measured.count, 5))깡 평균, 1분에 마신 공기").font(.subheadline).foregroundStyle(Color.sub)
                        Text(units.airText(recent.average)).heroFont()
                        if let change = recent.change {
                            Text(changeText(change, units.airText)).foregroundStyle(Color.text)
                        }
                    }
                    .accessibilityElement(children: .combine)
                }

                Picker("비교 기준", selection: $axis) {
                    ForEach(Axis.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                }
                .pickerStyle(.segmented)

                Text(pickedText(measured) ?? finding(measured))
                    .font(.subheadline)
                    .foregroundStyle(Color.text)
                    .frame(minHeight: 40, alignment: .topLeading)

                TrendChart(
                    points: points(measured),
                    xName: axis == .order ? "깡 순서" : axis == .temperature ? "수온(\(units.temperatureUnit))" : "평균 수심(\(units.depthUnit))",
                    yName: "분당 호흡량",
                    connected: axis == .order,
                    yText: { $0.formatted(.number.precision(.fractionLength(units.imperial ? 2 : 1))) },
                    picked: $picked
                )

                let places = Place.ranked(measured)
                if !places.isEmpty { byPlace(places) }

                Panel {
                    Text("어떻게 계산했나요?").font(.body.bold()).foregroundStyle(Color.title)
                    Text("쓴 공기를 시간과 평균 수압으로 나눴어요. 그래서 수심이 다른 다이브끼리도 비교할 수 있어요. 탱크 압력이 있는 \(measured.count)깡만 넣었어요.")
                        .font(.subheadline).foregroundStyle(Color.text)
                    Text("공기 계획은 잔압계를 보고 정하세요.").font(.subheadline.bold()).foregroundStyle(Color.title)
                }
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 16)
        }
        .background(Color.ground)
        .navigationTitle("호흡량")
        .navigationBarTitleDisplayMode(.inline)
    }

    /// 그래프는 화면 단위로 그려요.
    private func points(_ dives: [Dive]) -> [TrendChart.Point] {
        dives.enumerated().compactMap { index, dive in
            guard let air = dive.air else { return nil }
            let x: Double? = switch axis {
            case .order: Double(index + 1)
            case .temperature: dive.temperature.map(units.temperature)
            case .depth: dive.averageDepth.map(units.depth)
            }
            return x.map { TrendChart.Point(id: dive.id, x: $0, y: units.air(air)) }
        }
    }

    private func pickedText(_ dives: [Dive]) -> String? {
        guard let dive = dives.first(where: { $0.id == picked }), let air = dive.air else { return nil }
        let parts = [
            "\(dive.dayText) \(dive.placeName)",
            "분당 \(units.airText(air))",
            dive.temperature.map(units.temperatureText),
            dive.averageDepth.map { "평균 \(units.depthText($0))" },
        ]
        return parts.compactMap(\.self).joined(separator: " · ")
    }

    /// 고른 기준에서 보이는 경향 한 줄
    private func finding(_ dives: [Dive]) -> String {
        let trend = slope(points(dives).map { ($0.x, $0.y) })
        switch axis {
        case .order:
            return "그래프를 훑으면 그날의 기록이 보여요."
        case .temperature:
            guard let trend else { return "수온과는 뚜렷한 관계가 없어요." }
            return "물이 \(trend < 0 ? "찰수록" : "따뜻할수록") 공기를 더 많이 마시는 편이에요."
        case .depth:
            guard let trend else { return "수심과는 뚜렷한 관계가 없어요." }
            return "\(trend < 0 ? "얕을수록" : "깊을수록") 공기를 더 많이 마시는 편이에요."
        }
    }

    private func byPlace(_ places: [Place]) -> some View {
        let rows = places.map { place in
            (name: place.name, count: place.dives.count, air: place.dives.compactMap(\.air).reduce(0, +) / Double(place.dives.count))
        }.sorted { $0.air < $1.air }
        return Panel {
            Text("장소별 평균").font(.body.bold()).foregroundStyle(Color.title)
            ForEach(rows, id: \.name) { row in
                HStack(alignment: .firstTextBaseline) {
                    Text(row.name).foregroundStyle(Color.title)
                    Text("\(row.count)깡").font(.subheadline).foregroundStyle(Color.text)
                    Spacer()
                    Text(units.airText(row.air)).monospacedDigit().foregroundStyle(Color.title)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }
}
