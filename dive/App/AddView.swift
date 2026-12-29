import SwiftData
import SwiftUI

/// 기록을 어디서 가져올지 고르는 시트
struct AddView: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    Text("어디서 가져올까요?").titleFont().padding(.bottom, 4)
                    source("Oceanic+ 파일", "로그북에서 내보낸 파일을 골라요")
                    source("Apple 건강", "워치가 남긴 수심과 수온을 가져와요")
                    PanelLink {
                        WriteView { dismiss() }
                    } content: {
                        Figure(label: "종이 로그북도 옮겨 적을 수 있어요", value: "직접 쓰기")
                    }
                }
                .padding(20)
                .padding(.top, 12)
            }
            .background(Color.ground)
        }
        .presentationDetents([.medium, .large])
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

/// 다이브 하나를 직접 쓰는 화면
private struct WriteView: View {
    let done: () -> Void
    @Environment(\.modelContext) private var context
    @Environment(\.units) private var units
    @AppStorage("mode") private var mode = Mode.scuba
    @State private var start = Date.now
    @State private var place = ""
    @State private var minutes: Double?
    @State private var longest: Double?
    @State private var maxDepth: Double?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("다이브를 적어 주세요").titleFont()
                Picker("활동", selection: $mode) {
                    ForEach(Mode.allCases) { Text($0.name).tag($0) }
                }
                .pickerStyle(.segmented)
                DatePicker("들어간 시각", selection: $start, in: ...Date.now).foregroundStyle(Color.title)
                Panel {
                    Text("장소").font(.subheadline).foregroundStyle(Color.text)
                    TextField("예: 문섬", text: $place).font(.title2.bold()).foregroundStyle(Color.title).accessibilityLabel("장소")
                }
                NumberField(label: "최대 수심", unit: units.depthUnit, value: $maxDepth)
                NumberField(label: "시간", unit: "분", value: $minutes)
                if mode == .free {
                    NumberField(label: "가장 오래 잠수한 시간", unit: "초", value: $longest)
                }
            }
            .padding(20)
        }
        .background(Color.ground)
        .scrollDismissesKeyboard(.interactively)
        .bottomButton("기록 저장하기", disabled: (maxDepth ?? 0) <= 0 || (minutes ?? 0) <= 0) {
            let dive = Dive(
                mode: mode,
                start: start,
                duration: (minutes ?? 0) * 60,
                maxDepth: (maxDepth ?? 0) / units.depth(1),
                place: place.trimmingCharacters(in: .whitespaces)
            )
            if mode == .free { dive.longest = longest }
            context.insert(dive)
            done()
        }
    }
}
