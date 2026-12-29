import SwiftData
import SwiftUI

/// 기록을 어디서 가져올지 고르는 시트
struct AddView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var height = PresentationDetent.medium

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    Text("어디서 가져올까요?").titleFont().padding(.bottom, 4)
                    source("Oceanic+ 파일", "로그북에서 내보낸 파일을 골라요")
                    source("Apple 건강", "워치가 남긴 수심과 수온을 가져와요")
                    PanelLink {
                        // 절반 높이에서 키보드가 뜨면 아래 칸까지 못 올라갈 때가 있어서, 양식은 끝까지 키워서 열어요.
                        WriteView { dismiss() }.onAppear { height = .large }
                    } content: {
                        Figure(label: "종이 로그북도 옮겨 적을 수 있어요", value: "직접 쓰기")
                    }
                }
                .padding(20)
                .padding(.top, 12)
            }
            .background(Color.ground)
        }
        .presentationDetents([.medium, .large], selection: $height)
        .presentationDragIndicator(.visible)
    }

    private func source(_ name: String, _ note: String) -> some View {
        Panel {
            HStack {
                Figure(label: note, value: name)
                Spacer(minLength: 8)
                Text("준비 중").font(.subheadline).foregroundStyle(Color.text)
            }
        }
    }
}

/// 다이브 하나를 직접 쓰거나, 직접 쓴 다이브를 고치는 화면
struct WriteView: View {
    var dive: Dive?
    let done: () -> Void
    @Environment(\.modelContext) private var context
    @Environment(\.units) private var units
    @AppStorage("mode") private var usualMode = Mode.scuba
    @State private var mode = Mode.scuba
    @State private var start = Date.now
    @State private var place = ""
    @State private var maxDepth: Double?
    @State private var minutes: Double?
    @State private var longest: Double?
    @State private var temperature: Double?
    @State private var failed = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text(dive == nil ? "다이브를 적어 주세요" : "기록을 고쳐 주세요").titleFont()
                Picker("활동", selection: $mode) {
                    ForEach(Mode.allCases) { Text($0.name).tag($0) }
                }
                .pickerStyle(.segmented)
                DatePicker("들어간 시각", selection: $start, in: ...Date.now).foregroundStyle(Color.title)
                FieldPanel { typing in
                    Text("장소").font(.subheadline).foregroundStyle(Color.text)
                    TextField("예: 문섬", text: $place).focused(typing).font(.title2.bold()).foregroundStyle(Color.title).accessibilityLabel("장소")
                }
                NumberField(label: "최대 수심", unit: units.depthUnit, value: $maxDepth)
                if let problem { Text(problem).bold().foregroundStyle(Color.warn) }
                NumberField(label: "시간", unit: "분", value: $minutes)
                if mode == .free {
                    NumberField(label: "가장 오래 잠수한 시간", unit: "초", value: $longest)
                }
                NumberField(label: "수온 (몰라도 괜찮아요)", unit: units.temperatureUnit, value: $temperature)
            }
            .padding(20)
        }
        .background(Color.ground)
        .scrollDismissesKeyboard(.interactively)
        .bottomButton("기록 저장하기", disabled: (maxDepth ?? 0) <= 0 || (minutes ?? 0) <= 0 || problem != nil, action: save)
        .saveFailedAlert($failed)
        .onAppear {
            mode = dive?.mode ?? usualMode
            guard let dive else { return }
            start = dive.start
            place = dive.place
            maxDepth = (units.depth(dive.maxDepth) * 10).rounded() / 10
            minutes = dive.duration / 60
            longest = dive.longest
            temperature = dive.temperature.map { (units.temperature($0) * 10).rounded() / 10 }
        }
    }

    /// 공기 기록에 이미 넣은 평균 수심보다 얕게 고치면 호흡량이 틀어져요.
    private var problem: String? {
        guard let average = dive?.averageDepth, let maxDepth, maxDepth / units.depth(1) < average else { return nil }
        return "평균 수심 \(units.depthText(average))보다 깊어야 해요."
    }

    private func save() {
        let saved = dive ?? Dive(mode: mode, start: start, duration: 0, maxDepth: 0, place: "")
        saved.mode = mode
        saved.start = start
        saved.duration = (minutes ?? 0) * 60
        saved.maxDepth = (maxDepth ?? 0) / units.depth(1)
        saved.place = place.trimmingCharacters(in: .whitespaces)
        saved.longest = mode == .free ? longest : nil
        saved.temperature = temperature.map(units.celsius)
        if dive == nil { context.insert(saved) }
        do {
            try context.save()
            if dive == nil { usualMode = mode }
            done()
        } catch {
            if dive == nil { context.delete(saved) }
            failed = true
        }
    }
}
