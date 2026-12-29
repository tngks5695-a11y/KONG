import Charts
import SwiftUI

/// 수면을 위에 둔 수심 그래프. 훑으면 그 순간의 값을 보여줘요.
struct DepthChart: View {
    private struct Point {
        let minute: Double
        let depth: Double
        /// 값이 끊기면 번호가 바뀌어서 선도 끊겨요.
        let part: Int
    }

    private let samples: [Sample]
    private let points: [Point]
    private let units: Units
    @State private var minute: Double?

    init(samples: [Sample], units: Units) {
        self.samples = samples
        self.units = units
        var part = 0
        var points: [Point] = []
        for sample in samples {
            if let depth = sample.d {
                points.append(Point(minute: sample.t / 60, depth: units.depth(depth), part: part))
            } else {
                part += 1
            }
        }
        self.points = points
    }

    var body: some View {
        let moment = minute.flatMap { minute in samples.min { abs($0.t / 60 - minute) < abs($1.t / 60 - minute) } }
        let end = max(samples.last?.t ?? 0, 60) / 60
        VStack(alignment: .leading, spacing: 12) {
            Text(moment.map(readout) ?? "그래프를 훑으면 그 순간이 보여요")
                .font(.subheadline)
                .monospacedDigit()
                .foregroundStyle(moment == nil ? Color.sub : Color.title)
            Chart {
                AreaPlot(points, x: .value("분", \.minute), y: .value("수심", \.depth), series: .value("구간", \.part), stacking: .unstacked)
                    .foregroundStyle(Color.brand.opacity(0.12))
                LinePlot(points, x: .value("분", \.minute), y: .value("수심", \.depth), series: .value("구간", \.part))
                    .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                    .foregroundStyle(Color.brand)
                if let moment {
                    RuleMark(x: .value("분", moment.t / 60)).lineStyle(StrokeStyle(lineWidth: 1)).foregroundStyle(Color.sub)
                    if let depth = moment.d {
                        PointMark(x: .value("분", moment.t / 60), y: .value("수심", units.depth(depth)))
                            .symbolSize(100)
                            .foregroundStyle(Color.brand)
                    }
                }
            }
            .chartXScale(domain: 0...end)
            .chartYScale(domain: .automatic(reversed: true))
            .chartYAxis {
                AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { value in
                    AxisGridLine().foregroundStyle(Color.panel)
                    // 얕거나 짧은 기록은 눈금이 1보다 촘촘해서, 딱 떨어지는 눈금에만 적어요.
                    if let depth = value.as(Double.self), depth == depth.rounded() {
                        AxisValueLabel("\(Int(depth))\(units.depthUnit)").foregroundStyle(Color.sub)
                    }
                }
            }
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 5)) { value in
                    // 오른쪽 끝에 붙은 글자는 잘려서 빼요.
                    if let minute = value.as(Double.self), minute == minute.rounded(), minute < end * 0.88 {
                        AxisValueLabel("\(Int(minute))분").foregroundStyle(Color.sub)
                    }
                }
            }
            // 손을 떼면 nil이 오는데, 마지막에 본 순간은 남겨 둬요.
            .chartXSelection(value: Binding(get: { minute }, set: { minute = $0 ?? minute }))
            .accessibilityLabel("수심 그래프")
            .frame(height: 220)
            .plotText()
        }
    }

    private func readout(_ sample: Sample) -> String {
        [
            timeText(sample.t),
            sample.d.map(units.depthText) ?? "수심 끊김",
            sample.w.map(units.temperatureText),
            sample.h.map { "심박 \(Int($0))" },
        ].compactMap(\.self).joined(separator: " · ")
    }
}
