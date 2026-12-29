import SwiftData
import SwiftUI

@main
struct DiveLogApp: App {
    @AppStorage("imperial") private var imperial = false
    @AppStorage("onboarded") private var onboarded = false
    @Environment(\.scenePhase) private var scenePhase
    private let container: ModelContainer

    init() {
        #if DEBUG
        // `-sample`로 켜면 설정을 비우고 가짜 기록 20개를 메모리에만 넣어요.
        let sample = ProcessInfo.processInfo.arguments.contains("-sample")
        #else
        let sample = false
        #endif
        // 저장소를 못 열면 멈춰요. 빈 앱으로 열리면 기록이 사라진 줄 알고 앱을 지울 수 있어요.
        container = try! ModelContainer(for: Dive.self, configurations: ModelConfiguration(isStoredInMemoryOnly: sample))
        #if DEBUG
        if sample {
            UserDefaults.standard.removePersistentDomain(forName: Bundle.main.bundleIdentifier!)
            SampleData.insert(into: container.mainContext)
        }
        #endif
    }

    var body: some Scene {
        WindowGroup {
            Group {
                if onboarded { MainView() } else { Onboarding() }
            }
            .environment(\.units, Units(imperial: imperial))
            .tint(Color.brand)
        }
        .modelContainer(container)
        .onChange(of: scenePhase) {
            // 장소, 메모, 사진, 지우기는 저장 버튼이 없어서 앱을 나가는 순간 저장해요.
            if scenePhase != .active { try? container.mainContext.save() }
        }
    }
}

private struct MainView: View {
    /// 지운 기록이 홈 탭에 열려 있을 수 있어서, 지울 때마다 홈을 첫 화면으로 되돌려요.
    @State private var deletions = 0

    var body: some View {
        TabView {
            Tab("홈", systemImage: "house.fill") { HomeView().id(deletions) }
            Tab("기록", systemImage: "list.bullet") { LogList { deletions += 1 } }
            Tab("설정", systemImage: "gearshape.fill") { SettingsView() }
        }
    }
}
