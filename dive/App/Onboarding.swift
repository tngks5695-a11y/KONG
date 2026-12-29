import SwiftUI

/// 첫 실행. 한 화면에 하나씩 물어보거나 알려줘요.
struct Onboarding: View {
    @AppStorage("mode") private var mode = Mode.scuba
    @AppStorage("onboarded") private var onboarded = false
    @State private var step = 0

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                switch step {
                case 0: activity
                case 1: safety
                default: sources
                }
            }
            .padding(.horizontal, 20)
            .padding(.top, 48)
        }
        .background(Color.ground)
        .bottomButton(["안전 안내 보기", "알겠어요, 계속하기", "시작하기"][step]) {
            if step == 2 { onboarded = true } else { withAnimation(.snappy) { step += 1 } }
        }
    }

    @ViewBuilder private var activity: some View {
        Text("어떤 다이빙을 주로 하세요?").titleFont()
        ForEach(Mode.allCases) { item in
            Button { mode = item } label: {
                Panel {
                    HStack {
                        Text(item.name).font(.body.bold()).foregroundStyle(Color.title)
                        Spacer()
                        Image(systemName: mode == item ? "checkmark.circle.fill" : "circle")
                            .font(.title2)
                            .foregroundStyle(mode == item ? Color.brand : Color.text)
                    }
                }
            }
            .buttonStyle(.plain)
            .accessibilityAddTraits(mode == item ? .isSelected : [])
        }
    }

    @ViewBuilder private var safety: some View {
        Text("다녀온 뒤에 보는\n기록 앱이에요").titleFont()
        Text("잠수 중에 수심이나 시간을 재지 않아요.").foregroundStyle(Color.text)
        Panel {
            Label("꼭 지켜 주세요", systemImage: "exclamationmark.triangle.fill").font(.body.bold()).foregroundStyle(Color.warn)
            Text(safetyNotice).foregroundStyle(Color.title)
        }
    }

    @ViewBuilder private var sources: some View {
        Text("Oceanic+ 기록을\n불러올 수 있어요").titleFont()
        Panel { Figure(label: "로그북에서 내보낸 파일로", value: "Oceanic+ 파일", note: "로그북 전체를 한 번에 가져와요.") }
        Panel { Figure(label: "워치가 저절로 남긴 기록으로", value: "Apple 건강", note: "수심과 수온을 가져와요.") }
    }
}
