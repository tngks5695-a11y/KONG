import Charts
import SwiftUI

/// 다이브 하나를 점 하나로 그리고, 훑으면 가장 가까운 점을 골라 주는 그래프
struct TrendChart: View {
    struct Point: Identifiable {
        let id: UUID
        let x: Double
        let y: Double
    }

    let points: [Point]
    let xName: String
    let yName: String
    /// 순서대로 이어 볼 때만 선과 평균을 그려요.
    let connected: Bool
    var yText: (Double) -> String
    @Binding var picked: UUID?

    var body: some View {
        // 점 하나로는 달라진 걸 볼 수 없어요.
        if points.count > 1 { chart }
    }

    @ViewBuilder private var chart: some View {
        let xs = points.map(\.x), low = xs.min() ?? 0, high = xs.max() ?? 0
        let margin = max((high - low) * 0.05, 0.5)
        Chart {
            if connected, let average = points.map(\.y).average {
                RuleMark(y: .value("평균", average))
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [6, 4]))
                    .foregroundStyle(Color.sub)
                    // 점이 평균보다 아래에 있는 쪽에 적어야 선과 겹치지 않아요.
                    .annotation(position: .top, alignment: (points.last?.y ?? 0) < average ? .trailing : .leading, spacing: 2) {
                        Text("평균 \(yText(average))").font(.footnote).foregroundStyle(Color.text).padding(.trailing, 12)
                    }
                ForEach(points) { point in
                    LineMark(x: .value(xName, point.x), y: .value(yName, point.y))
                        .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                        .foregroundStyle(Color.brand)
                }
            }
            ForEach(points) { point in
                PointMark(x: .value(xName, point.x), y: .value(yName, point.y))
                    .symbol {
                        // 점이 겹쳐도 보이게 배경색 테두리를 둘러요.
                        Circle().fill(Color.brand).stroke(Color.ground, lineWidth: 2)
                            .frame(width: point.id == picked ? 20 : 12)
                    }
            }
        }
        .chartXScale(domain: low - margin...high + margin)
        // 값이 모두 같으면 세로축이 거꾸로 그려져서, 그때만 0부터 그려요.
        .chartYScale(domain: .automatic(includesZero: Set(points.map(\.y)).count == 1))
        .chartXAxis {
            AxisMarks { value in
                if let x = value.as(Double.self), x == x.rounded() { AxisValueLabel(x.formatted(), anchor: .top).foregroundStyle(Color.sub) }
            }
        }
        .chartYAxis {
            AxisMarks { value in
                AxisGridLine().foregroundStyle(Color.panel)
                AxisValueLabel { if let y = value.as(Double.self) { Text(yText(y)) } }.foregroundStyle(Color.sub)
            }
        }
        .chartXAxisLabel { Text(xName).foregroundStyle(Color.sub) }
        .chartXSelection(value: Binding(
            get: { points.first { $0.id == picked }?.x },
            set: { x in
                guard let x else { return }
                picked = points.min { abs($0.x - x) < abs($1.x - x) }?.id
            }
        ))
        .frame(height: 240)
        .plotText()
    }
}
