import MapKit
import SwiftUI

/// 이름이 같은 다이브를 한 장소로 묶어요. 활동은 한 가지만, 다이브는 하나 이상 넣어요.
struct Place: Identifiable {
    let name: String
    let dives: [Dive]

    var id: String { name }
    var coordinate: CLLocationCoordinate2D? { dives.lazy.compactMap(\.coordinate).first }
    var countText: String { dives[0].mode.count(dives.count) }

    /// 많이 간 순
    static func ranked(_ dives: [Dive]) -> [Place] {
        // 이름 앞뒤에 빈칸이 섞여도 같은 곳이에요.
        Dictionary(grouping: dives) { $0.place.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.key.isEmpty }
            .map { Place(name: $0.key, dives: $0.value) }
            .sorted { ($1.dives.count, $0.name) < ($0.dives.count, $1.name) }
    }
}

/// 장소마다 숫자 하나씩 보여주는 회색 면
struct PlaceTable: View {
    let title: String
    let dives: [Dive]
    let value: ([Dive]) -> Double?
    let text: (Double) -> String
    let order: (Double, Double) -> Bool

    var body: some View {
        let rows = Place.ranked(dives)
            .compactMap { place in value(place.dives).map { (place: place, value: $0) } }
            .sorted { order($0.value, $1.value) }
        if !rows.isEmpty {
            Panel {
                Text(title).font(.body.bold()).foregroundStyle(Color.title)
                ForEach(rows, id: \.place.id) { row in
                    HStack(alignment: .firstTextBaseline) {
                        Text(row.place.name).foregroundStyle(Color.title)
                        Text(row.place.countText).font(.subheadline).foregroundStyle(Color.text)
                        Spacer()
                        Text(text(row.value)).monospacedDigit().foregroundStyle(Color.title)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
        }
    }
}

struct PlacesView: View {
    let places: [Place]
    @Environment(\.units) private var units
    @State private var camera = MapCameraPosition.automatic
    /// 지금 보이는 지도의 높이(위도)
    @State private var span = 0.0

    /// 지도에서 겹칠 만큼 가까운 장소를 한 점으로 묶어요. 자리는 그중 가장 많이 간 곳이에요.
    private var pins: [Place] {
        var groups: [[Place]] = []
        for place in places {
            guard let here = place.coordinate else { continue }
            let near = groups.firstIndex { group in
                guard let there = group[0].coordinate else { return false }
                return max(abs(here.latitude - there.latitude), abs(here.longitude - there.longitude)) < span * 0.12
            }
            if let near { groups[near].append(place) } else { groups.append([place]) }
        }
        return groups.map { group in
            Place(name: group.count == 1 ? group[0].name : "\(group[0].name) 외 \(group.count - 1)곳", dives: group.flatMap(\.dives))
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if places.contains(where: { $0.coordinate != nil }) {
                    Map(position: $camera) {
                        ForEach(pins) { pin in
                            if let coordinate = pin.coordinate {
                                Annotation(pin.name, coordinate: coordinate) {
                                    Text("\(pin.dives.count)")
                                        .font(.subheadline.bold())
                                        .foregroundStyle(.white)
                                        .frame(minWidth: 32, minHeight: 32)
                                        .background(Color.button, in: .circle)
                                        .accessibilityLabel("\(pin.name) \(pin.countText)")
                                }
                            }
                        }
                    }
                    .onMapCameraChange {
                        // 자동 맞춤을 그대로 두면 점을 묶을 때마다 지도가 다시 움직여서 깜빡일 수 있어요.
                        if camera == .automatic { camera = .region($0.region) }
                        span = $0.region.span.latitudeDelta
                    }
                    .plotText()
                    .safeAreaPadding(20)
                    .frame(height: 320)
                    .clipShape(.rect(cornerRadius: 20))
                }

                ForEach(places) { place in
                    Button {
                        guard let coordinate = place.coordinate else { return }
                        withAnimation { camera = .region(MKCoordinateRegion(center: coordinate, latitudinalMeters: 8000, longitudinalMeters: 8000)) }
                    } label: {
                        Panel {
                            HStack {
                                Figure(
                                    label: place.name,
                                    value: place.countText,
                                    note: "가장 깊이 \(units.depthText(place.dives.map(\.maxDepth).max() ?? 0))"
                                )
                                Spacer()
                                if place.coordinate != nil {
                                    Image(systemName: "mappin.and.ellipse").foregroundStyle(Color.text).accessibilityLabel("지도에서 보기")
                                }
                            }
                        }
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 16)
        }
        .background(Color.ground)
        .navigationTitle("다녀온 곳")
        .navigationBarTitleDisplayMode(.inline)
    }
}
