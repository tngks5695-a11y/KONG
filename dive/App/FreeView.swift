import SwiftUI

/// 프리다이빙 분석
struct FreeView: View {
    /// 오래된 순
    let dives: [Dive]
    @Environment(\.units) private var units
    @State private var showsTime = false
    @State private var picked: UUID?

    var body: some View {
        let value: (Dive) -> Double? = { showsTime ? $0.longest : $0.maxDepth }
        let best = dives.max { (value($0) ?? 0) < (value($1) ?? 0) }
        let shown = dives.first { $0.id == picked } ?? best
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if dives.contains(where: { $0.longest != nil }) {
                    Picker("보기", selection: $showsTime) {
                        Text("수심").tag(false)
                        Text("시간").tag(true)
                    }
                    .pickerStyle(.segmented)
                }

                if let shown, let number = value(shown) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(shown.id == best?.id ? "내 최고 기록" : "고른 기록").font(.subheadline).foregroundStyle(Color.sub)
                        Text(showsTime ? timeText(number) : units.depthText(number)).heroFont()
                        Text("\(shown.dayText) · \(shown.placeName)").foregroundStyle(Color.text)
                    }
                    .accessibilityElement(children: .combine)
                }

                TrendChart(
                    points: dives.enumerated().compactMap { index, dive in
                        value(dive).map { TrendChart.Point(id: dive.id, x: Double(index + 1), y: showsTime ? $0 / 60 : units.depth($0)) }
                    },
                    xName: "들어간 순서",
                    yName: showsTime ? "가장 오래 잠수한 시간" : "가장 깊은 수심",
                    connected: true,
                    yText: { showsTime ? timeText($0 * 60) : "\($0.formatted(.number.precision(.fractionLength(0...1))))\(units.depthUnit)" },
                    picked: $picked
                )

                PlaceTable(
                    title: "장소별 최고",
                    dives: dives,
                    value: { $0.compactMap(value).max() },
                    text: { showsTime ? timeText($0) : units.depthText($0) },
                    order: >
                )
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 16)
        }
        .background(Color.ground)
        .navigationTitle("프리다이빙")
        .navigationBarTitleDisplayMode(.inline)
        .onChange(of: showsTime) { picked = nil }
    }
}
