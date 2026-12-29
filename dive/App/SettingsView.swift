import SwiftUI

struct SettingsView: View {
    @AppStorage("imperial") private var imperial = false
    @AppStorage("tankLiters") private var usualLiters = 11.1

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    Panel {
                        Text("단위").font(.body.bold()).foregroundStyle(Color.title)
                        Picker("단위", selection: $imperial) {
                            Text("m · ℃ · bar").tag(false)
                            Text("ft · ℉ · psi").tag(true)
                        }
                        .pickerStyle(.segmented)
                    }
                    Panel {
                        Text("자주 쓰는 탱크").font(.body.bold()).foregroundStyle(Color.title)
                        TankPicker(liters: $usualLiters)
                    }
                    Panel {
                        row("건강 앱 연결")
                        row("CSV·UDDF로 내보내기")
                    }
                    Panel {
                        Text("안전 안내").font(.body.bold()).foregroundStyle(Color.title)
                        Text(safetyNotice).foregroundStyle(Color.text)
                    }
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 16)
            }
            .background(Color.ground)
            .navigationTitle("설정")
        }
    }

    private func row(_ name: String) -> some View {
        HStack {
            Text(name).foregroundStyle(Color.title)
            Spacer()
            Text("준비 중").font(.subheadline).foregroundStyle(Color.text)
        }
        .accessibilityElement(children: .combine)
    }
}

let safetyNotice = "인증된 다이브 컴퓨터와 함께 쓰고, 혼자 들어가지 마세요."
