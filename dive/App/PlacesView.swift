import MapKit
import SwiftUI

/// 이름이 같은 다이브를 한 장소로 묶어요.
struct Place: Identifiable {
    let name: String
    let dives: [Dive]

    var id: String { name }
    var coordinate: CLLocationCoordinate2D? { dives.lazy.compactMap(\.coordinate).first }

    /// 많이 간 순
    static func ranked(_ dives: [Dive]) -> [Place] {
        Dictionary(grouping: dives.filter { !$0.place.isEmpty }, by: \.place)
            .map { Place(name: $0.key, dives: $0.value) }
            .sorted { ($1.dives.count, $0.name) < ($0.dives.count, $1.name) }
    }
}

struct PlacesView: View {
    let places: [Place]
    let mode: Mode
    @Environment(\.units) private var units
    @State private var camera = MapCameraPosition.automatic

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if places.contains(where: { $0.coordinate != nil }) {
                    Map(position: $camera) {
                        ForEach(places) { place in
                            if let coordinate = place.coordinate {
                                Annotation(place.name, coordinate: coordinate) {
                                    Text("\(place.dives.count)")
                                        .font(.subheadline.bold())
                                        .foregroundStyle(.white)
                                        .frame(minWidth: 32, minHeight: 32)
                                        .background(Color.button, in: .circle)
                                }
                            }
                        }
                    }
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
                                    value: mode.count(place.dives.count),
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
