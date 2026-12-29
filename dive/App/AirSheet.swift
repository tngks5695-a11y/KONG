import SwiftUI

/// 탱크 압력을 넣으면 호흡량을 바로 보여주는 시트
struct AirSheet: View {
    let dive: Dive
    @AppStorage("tankLiters") private var usualLiters = 11.1
    @Environment(\.units) private var units
    @Environment(\.dismiss) private var dismiss
    @Environment(\.modelContext) private var context
    @State private var liters = 11.1
    @State private var start: Double?
    @State private var end: Double?
    @State private var averageDepth: Double?
    @State private var failed = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("탱크 압력을 알려 주세요").titleFont()
                NumberField(label: "시작 압력", unit: units.pressureUnit, value: $start)
                NumberField(label: "끝 압력", unit: units.pressureUnit, value: $end)
                if let problem { Text(problem).bold().foregroundStyle(Color.warn) }
                // 수심 그래프가 있으면 거기서 계산한 값을 써요.
                if dive.log == nil {
                    NumberField(label: "평균 수심", unit: units.depthUnit, value: $averageDepth)
                }
                TankPicker(title: "탱크 크기", liters: $liters)
            }
            .padding(20)
        }
        .background(Color.ground)
        .scrollDismissesKeyboard(.interactively)
        // 계산한 값은 키보드에 가리지 않는 저장 버튼에 보여줘요.
        .bottomButton(air.map { "호흡량 분당 \(units.airText($0))로 저장하기" } ?? "공기 기록 저장하기", disabled: air == nil) {
            dive.tankLiters = liters
            dive.tankStart = tank?.start
            dive.tankEnd = tank?.end
            dive.averageDepth = depth
            // 자동 저장은 몇 초 늦어서, 그 사이에 앱이 꺼지면 방금 넣은 값이 사라져요.
            do {
                try context.save()
                usualLiters = liters
                dismiss()
            } catch {
                failed = true
            }
        }
        .saveFailedAlert($failed)
        .presentationDragIndicator(.visible)
        .onAppear {
            liters = dive.tankLiters ?? usualLiters
            start = dive.tankStart.map { units.pressure($0).rounded() }
            end = dive.tankEnd.map { units.pressure($0).rounded() }
            averageDepth = dive.averageDepth.map { (units.depth($0) * 10).rounded() / 10 }
        }
    }

    /// 화면 단위로 받은 값을 bar와 m로 되돌려요.
    private var tank: Tank? {
        guard let start, let end else { return nil }
        return Tank(liters: liters, start: start / units.pressure(1), end: end / units.pressure(1))
    }

    private var depth: Double? {
        dive.log == nil ? averageDepth.map { $0 / units.depth(1) } : dive.averageDepth
    }

    private var air: Double? {
        guard problem == nil, let tank, let depth else { return nil }
        return tank.perMinute(minutes: dive.duration / 60, averageDepth: depth)
    }

    private var problem: String? {
        if let start, let end, start <= end { return "끝 압력은 시작 압력보다 작아야 해요." }
        if dive.log == nil, let depth, depth > dive.maxDepth { return "평균 수심은 최대 수심보다 얕아야 해요." }
        return nil
    }
}

struct TankPicker: View {
    let title: String
    @Binding var liters: Double

    var body: some View {
        Panel {
            Text(title).font(.body.bold()).foregroundStyle(Color.title)
            Picker(title, selection: $liters) {
                ForEach([10, 11.1, 12, 15], id: \.self) { Text("\($0.formatted())L").tag($0) }
            }
            .pickerStyle(.segmented)
            Text("알루미늄 80은 11.1L예요.").font(.subheadline).foregroundStyle(Color.text)
        }
    }
}

struct NumberField: View {
    let label: String
    let unit: String
    @Binding var value: Double?

    var body: some View {
        FieldPanel { typing in
            Text(label).font(.subheadline).foregroundStyle(Color.text)
            HStack(alignment: .firstTextBaseline) {
                TextField("0", value: $value, format: .number)
                    .focused(typing)
                    .keyboardType(.decimalPad)
                    .font(.title2.bold())
                    .monospacedDigit()
                    .foregroundStyle(Color.title)
                    .accessibilityLabel(label)
                Text(unit).foregroundStyle(Color.text)
            }
        }
    }
}
