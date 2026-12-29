import SwiftData
import SwiftUI

@main
struct DiveLogApp: App {
    @AppStorage("imperial") private var imperial = false
    @AppStorage("onboarded") private var onboarded = false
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
    }
}

private struct MainView: View {
    var body: some View {
        TabView {
            Tab("홈", systemImage: "house.fill") { HomeView() }
            Tab("기록", systemImage: "list.bullet") { LogList() }
            Tab("설정", systemImage: "gearshape.fill") { SettingsView() }
        }
    }
}
