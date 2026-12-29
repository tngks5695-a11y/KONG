import SwiftData
import SwiftUI

struct LogList: View {
    let deleted: () -> Void
    @Query(sort: \Dive.start, order: .reverse) private var dives: [Dive]
    @Environment(\.modelContext) private var context
    @State private var deleting: Dive?

    var body: some View {
        let months = Dictionary(grouping: dives) { Calendar.current.dateInterval(of: .month, for: $0.start)?.start ?? $0.start }
        NavigationStack {
            List {
                if dives.isEmpty { EmptyLog().logRowStyle() }
                ForEach(months.keys.sorted(by: >), id: \.self) { month in
                    Section {
                        ForEach(months[month] ?? []) { dive in
                            NavigationLink { LogDetail(dive: dive) } label: { LogRow(dive: dive) }
                                .logRowStyle()
                                .swipeActions {
                                    Button("지우기") { deleting = dive }.tint(Color.delete)
                                }
                        }
                    } header: {
                        Text(month, format: .dateTime.year().month())
                            .font(.subheadline.bold())
                            .foregroundStyle(Color.sub)
                            .logRowStyle()
                    }
                    .listSectionSeparator(.hidden)
                }
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
            .background(Color.ground)
            .navigationTitle("기록")
            .topBar { Text("기록").titleFont().accessibilityAddTraits(.isHeader) }
            .alert(
                "이 기록을 지울까요?",
                isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
                presenting: deleting
            ) { dive in
                Button("그대로 두기", role: .cancel) {}
                Button("기록 지우기", role: .destructive) {
                    context.delete(dive)
                    deleted()
                }
            } message: { dive in
                Text("\(dive.dayText) \(dive.placeName) 기록이에요. 사진과 메모도 함께 지워지고 되돌릴 수 없어요.")
            }
        }
    }
}

private extension View {
    func logRowStyle() -> some View {
        listRowInsets(EdgeInsets(top: 0, leading: 20, bottom: 0, trailing: 20))
            .listRowSeparator(.hidden)
            .listRowBackground(Color.ground)
    }
}

private struct LogRow: View {
    let dive: Dive
    @Environment(\.units) private var units

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 4) {
                Text(dive.placeName).font(.body.bold()).foregroundStyle(Color.title)
                Text("\(dive.mode.name) · \(timeText(dive.duration))").font(.subheadline).foregroundStyle(Color.sub)
            }
            Spacer(minLength: 8)
            Text(units.depthText(dive.maxDepth)).font(.body.bold()).monospacedDigit().foregroundStyle(Color.title)
        }
        .padding(.vertical, 10)
        .accessibilityElement(children: .combine)
    }
}
