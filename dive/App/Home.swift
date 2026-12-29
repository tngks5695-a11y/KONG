import Charts
import SwiftData
import SwiftUI

struct HomeView: View {
    @Query(sort: \Dive.start) private var all: [Dive]
    @AppStorage("mode") private var mode = Mode.scuba
    @Environment(\.units) private var units
    @State private var adding = false

    var body: some View {
        let dives = all.filter { $0.mode == mode }
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if let last = dives.last {
                        total(dives)
                        MonthChart(dives: dives)
                        highlight(dives)
                        FigureGrid(figures: basics(dives))
                        places(dives)
                        PanelLink {
                            LogDetail(dive: last)
                        } content: {
                            Figure(
                                label: "마지막 다이브",
                                value: last.placeName,
                                note: "\(last.dayText) · \(units.depthText(last.maxDepth)) · \(timeText(last.duration))"
                            )
                        }
                        // 열어 둔 기록의 날짜를 앞으로 고쳐도 새 마지막 다이브로 바뀌지 않게
                        .id(last.id)
                    } else {
                        EmptyLog()
                    }
                }
                .padding(.horizontal, 20)
                .padding(.bottom, 16)
            }
            .background(Color.ground)
            .topBar {
                Picker("활동", selection: $mode) {
                    ForEach(Mode.allCases) { Text($0.name).tag($0) }
                }
                .pickerStyle(.segmented)
            }
            .bottomButton("기록 가져오기") { adding = true }
            .sheet(isPresented: $adding) { AddView() }
        }
    }

    private func total(_ dives: [Dive]) -> some View {
        let month = dives.filter { Calendar.current.isDate($0.start, equalTo: .now, toGranularity: .month) }.count
        return VStack(alignment: .leading, spacing: 4) {
            Text("지금까지").font(.subheadline).foregroundStyle(Color.sub)
            Text(mode.count(dives.count)).heroFont()
            Text(month == 0 ? "이번 달은 아직 안 들어갔어요" : "이번 달 \(mode.count(month)) \(mode == .scuba ? "했어요" : "들어갔어요")")
                .foregroundStyle(Color.text)
        }
        .accessibilityElement(children: .combine)
        .padding(.top, 8)
    }

    private func basics(_ dives: [Dive]) -> [(String, String)] {
        let time = ("물에서 보낸 시간", timeText(dives.reduce(0) { $0 + $1.duration }))
        if mode == .free, let longest = dives.compactMap(\.longest).max() { return [time, ("가장 오래 잠수", timeText(longest))] }
        return [time, ("가장 깊은 수심", units.depthText(dives.map(\.maxDepth).max() ?? 0))]
    }

    /// 활동마다 가장 궁금한 숫자 하나
    @ViewBuilder private func highlight(_ dives: [Dive]) -> some View {
        switch mode {
        case .scuba:
            let airs = dives.compactMap(\.air)
            if let recent = recentChange(airs) {
                PanelLink {
                    AirView(dives: dives)
                } content: {
                    Figure(
                        label: "최근 호흡량",
                        value: "분당 \(units.airText(recent.average))",
                        note: recent.change.map { changeText($0, units.airText) }
                    )
                    Spacer(minLength: 8)
                    Sparkline(values: airs.suffix(10))
                }
            } else {
                Panel {
                    Figure(label: "최근 호흡량", value: "아직 없어요", note: "기록에 탱크 압력을 넣으면 계산해 드려요.")
                }
            }
        case .free:
            if let best = dives.max(by: { $0.maxDepth < $1.maxDepth }) {
                PanelLink {
                    FreeView(dives: dives)
                } content: {
                    Figure(label: "내 최고 수심", value: units.depthText(best.maxDepth), note: "\(best.dayText) · \(best.placeName)")
                    Spacer(minLength: 8)
                    Sparkline(values: dives.map(\.maxDepth).suffix(10))
                }
            }
        case .snorkel:
            EmptyView()
        }
    }

    @ViewBuilder private func places(_ dives: [Dive]) -> some View {
        let places = Place.ranked(dives)
        if let most = places.first {
            PanelLink {
                PlacesView(places: places)
            } content: {
                Figure(
                    label: "가장 많이 간 곳",
                    value: "\(most.name) \(most.countText)",
                    note: "모두 \(places.count)곳에 갔어요"
                )
            }
        }
    }
}

/// "그 전 5깡보다 1.6L 줄었어요"
func changeText(_ change: Double, _ format: (Double) -> String) -> String {
    let amount = format(abs(change))
    guard amount != format(0) else { return "그 전 5깡과 비슷해요" }
    return "그 전 5깡보다 \(amount) \(change < 0 ? "줄었어요" : "늘었어요")"
}

struct EmptyLog: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("아직 기록이 없어요").titleFont()
            Text("Oceanic+ 기록을 가져오거나 직접 써 보세요.").foregroundStyle(Color.text)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 24)
    }
}

/// 최근 12개월 동안 달마다 들어간 횟수
private struct MonthChart: View {
    let dives: [Dive]

    var body: some View {
        let calendar = Calendar.current
        let counts = Dictionary(grouping: dives) { calendar.dateInterval(of: .month, for: $0.start)?.start }
        let thisMonth = calendar.dateInterval(of: .month, for: .now)?.start ?? .now
        let months = (0..<12).reversed().compactMap { calendar.date(byAdding: .month, value: -$0, to: thisMonth) }
        Chart(months, id: \.self) { month in
            let count = counts[month]?.count ?? 0
            BarMark(x: .value("달", month, unit: .month), y: .value("횟수", count), width: 16)
                .foregroundStyle(Color.brand)
                .clipShape(.rect(topLeadingRadius: 4, topTrailingRadius: 4))
                .annotation(position: .top, spacing: 4) {
                    if count > 0 {
                        Text("\(count)").font(.footnote.bold()).foregroundStyle(Color.text)
                    }
                }
        }
        .chartYAxis(.hidden)
        // 글자가 커져도 맨 오른쪽 달이 잘리지 않게
        .chartXScale(range: .plotDimension(padding: 8))
        .chartXAxis {
            // 이번 달부터 거꾸로 한 달 걸러 적어요.
            AxisMarks(values: .stride(by: .month)) { value in
                if value.index % 2 == 1 {
                    AxisValueLabel(format: .dateTime.month(.defaultDigits), centered: true).foregroundStyle(Color.sub)
                }
            }
        }
        .frame(height: 130)
        .plotText()
        .accessibilityLabel("최근 12개월 횟수")
    }
}

/// 카드 안에 넣는 작은 추이 선. 값은 옆의 숫자가 읽어 주니 VoiceOver에서는 빼요.
private struct Sparkline: View {
    let values: [Double]

    var body: some View {
        Chart(Array(values.enumerated()), id: \.offset) { index, value in
            LineMark(x: .value("순서", index), y: .value("값", value))
                .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                .foregroundStyle(Color.brand)
            if index == values.count - 1 {
                PointMark(x: .value("순서", index), y: .value("값", value))
                    .symbolSize(50)
                    .foregroundStyle(Color.brand)
            }
        }
        .chartXAxis(.hidden)
        .chartYAxis(.hidden)
        .chartYScale(domain: .automatic(includesZero: false))
        .frame(width: 72, height: 40)
        // 값이 하나뿐이면 점만 떠서 무슨 뜻인지 알 수 없어요.
        .opacity(values.count > 1 ? 1 : 0)
        .accessibilityHidden(true)
    }
}
