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
        let average = points.reduce(0) { $0 + $1.y } / Double(max(points.count, 1))
        Chart {
            if connected {
                RuleMark(y: .value("평균", average))
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [6, 4]))
                    .foregroundStyle(Color.sub)
                    .annotation(position: .top, alignment: .trailing, spacing: 2) {
                        Text("평균 \(yText(average))").font(.footnote).foregroundStyle(Color.text)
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
        .chartXScale(domain: .automatic(includesZero: false))
        .chartYScale(domain: .automatic(includesZero: false))
        .chartYAxis {
            AxisMarks { value in
                AxisGridLine().foregroundStyle(Color.panel)
                AxisValueLabel { if let y = value.as(Double.self) { Text(yText(y)) } }
            }
        }
        .chartXAxisLabel(xName)
        .chartXSelection(value: Binding(
            get: { points.first { $0.id == picked }?.x },
            set: { x in
                guard let x else { return }
                picked = points.min { abs($0.x - x) < abs($1.x - x) }?.id
            }
        ))
        .frame(height: 240)
    }
}
