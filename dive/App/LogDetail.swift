import MapKit
import PhotosUI
import SwiftData
import SwiftUI

struct LogDetail: View {
    @Bindable var dive: Dive
    @Query(sort: \Dive.start) private var all: [Dive]
    @Environment(\.units) private var units
    @State private var samples: [Sample] = []
    @State private var writingAir = false
    @State private var rewriting = false

    var body: some View {
        let same = all.filter { $0.mode == dive.mode }
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 4) {
                    TextField("장소 이름", text: $dive.place).titleFont()
                    Text(subtitle(order: same.firstIndex(of: dive).map { $0 + 1 })).foregroundStyle(Color.text)
                }

                VStack(alignment: .leading, spacing: 4) {
                    Text("최대 수심").font(.subheadline).foregroundStyle(Color.sub)
                    Text(units.depthText(dive.maxDepth)).heroFont()
                }
                .accessibilityElement(children: .combine)

                if !samples.isEmpty { DepthChart(samples: samples, units: units) }
                FigureGrid(figures: facts)

                switch dive.mode {
                case .scuba:
                    air(average: same.filter { $0.id != dive.id }.compactMap(\.air).average)
                    if !samples.isEmpty { ScubaSafety(samples: samples) }
                case .free:
                    if !samples.isEmpty { PlungeList(plunges: samples.plunges) }
                case .snorkel:
                    EmptyView()
                }

                if let coordinate = dive.coordinate {
                    Map(initialPosition: .region(MKCoordinateRegion(center: coordinate, latitudinalMeters: 6000, longitudinalMeters: 6000))) {
                        Marker(dive.placeName, coordinate: coordinate).tint(Color.button)
                    }
                    .frame(height: 180)
                    .clipShape(.rect(cornerRadius: 20))
                    .allowsHitTesting(false)
                }

                PhotoRow(dive: dive)

                FieldPanel { typing in
                    Text("메모").font(.body.bold()).foregroundStyle(Color.title)
                    TextField("본 것, 조류, 시야를 적어 보세요", text: $dive.note, axis: .vertical).focused(typing).foregroundStyle(Color.title)
                }
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 16)
        }
        .background(Color.ground)
        .navigationBarTitleDisplayMode(.inline)
        .scrollDismissesKeyboard(.interactively)
        .task(id: dive.id) { samples = dive.samples }
        .sheet(isPresented: $writingAir) { AirSheet(dive: dive) }
        .toolbar {
            // 워치가 잰 값은 고치지 않아요.
            if dive.log == nil {
                Button { rewriting = true } label: { Text("기록 고치기").bold() }
            }
        }
        .sheet(isPresented: $rewriting) {
            WriteView(dive: dive) { rewriting = false }.presentationDragIndicator(.visible)
        }
    }

    private func subtitle(order: Int?) -> String {
        [
            dive.start.formatted(.dateTime.year().month().day().weekday().hour().minute()),
            order.map { dive.mode == .scuba ? "\($0)번째 깡" : "\($0)번째 \(dive.mode.name)" },
        ].compactMap(\.self).joined(separator: "\n")
    }

    private var facts: [(String, String)] {
        let figures: [(String, String)?] = [
            ("시간", timeText(dive.duration)),
            // 프리다이빙과 스노클링은 수면에 있던 시간이 섞여서 평균 수심이 뜻이 없어요.
            dive.mode == .scuba ? dive.averageDepth.map { ("평균 수심", units.depthText($0)) } : nil,
            dive.longest.map { ("가장 오래 잠수", timeText($0)) },
            dive.mode == .snorkel && !samples.isEmpty ? ("잠수 횟수", "\(samples.plunges.count)번") : nil,
            dive.temperature.map { ("가장 찬 수온", units.temperatureText($0)) },
            samples.compactMap(\.h).average.map { ("평균 심박", "\(Int($0))회") },
        ]
        return figures.compactMap(\.self)
    }

    private func air(average: Double?) -> some View {
        Panel {
            if let air = dive.air, let tank = dive.tank {
                Figure(
                    label: "호흡량",
                    value: "분당 \(units.airText(air))",
                    note: average.map { compare(air, with: $0) }
                )
                Text("\(units.pressureText(tank.start)) → \(units.pressureText(tank.end)) · \(tank.liters.formatted())L 탱크")
                    .font(.subheadline).monospacedDigit().foregroundStyle(Color.text)
            } else {
                Figure(label: "호흡량", value: "공기 기록이 없어요", note: "탱크 압력을 넣으면 1분에 얼마나 마셨는지 알려드려요.")
            }
            Button { writingAir = true } label: {
                Text(dive.air == nil ? "공기 기록 넣기" : "공기 기록 고치기").font(.body.bold()).frame(minHeight: 44)
            }
        }
    }

    private func compare(_ air: Double, with average: Double) -> String {
        let amount = units.airText(abs(air - average))
        guard amount != units.airText(0) else { return "내 평균과 비슷해요" }
        return "내 평균보다 \(amount) \(air < average ? "적게" : "많이") 마셨어요"
    }
}

/// 상승 속도와 안전정지. 기준은 분당 9m, 5m에서 3분
private struct ScubaSafety: View {
    let samples: [Sample]
    @Environment(\.units) private var units

    var body: some View {
        let ascent = samples.fastestAscent
        let stop = samples.safetyStop
        let deep = samples.contains { ($0.d ?? 0) > 10 }
        Panel {
            Figure(label: "가장 빠른 상승", value: "분당 \(units.depthText(ascent))")
            if ascent > 9 { Warning("분당 \(units.depthText(9))보다 빨랐어요") }
            if deep {
                Figure(label: "안전정지", value: stop > 0 ? timeText(stop) : "안 했어요")
                if stop < 180 { Warning("3분을 채우지 못했어요") }
            }
        }
    }
}

/// 색, 그림, 글자를 함께 써서 색을 못 봐도 알 수 있어요.
private struct Warning: View {
    let message: String

    init(_ message: String) { self.message = message }

    var body: some View {
        Label(message, systemImage: "exclamationmark.triangle.fill").font(.subheadline.bold()).foregroundStyle(Color.warn)
    }
}

/// 프리다이빙 회차별 기록. 휴식 기준은 앞 잠수 시간의 2배
private struct PlungeList: View {
    let plunges: [Plunge]
    @Environment(\.units) private var units

    var body: some View {
        let short = plunges.count { ($0.restRatio ?? 2) < 2 }
        Panel {
            Text("\(plunges.count)번 잠수했어요").font(.body.bold()).foregroundStyle(Color.title)
            if short > 0 { Warning("휴식이 짧았던 적이 \(short)번 있어요") }
            Text("앞 잠수 시간의 2배는 쉬는 게 기준이에요.").font(.subheadline).foregroundStyle(Color.text)
            ForEach(Array(plunges.enumerated()), id: \.offset) { index, plunge in
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text("\(index + 1)회").foregroundStyle(Color.text)
                        Spacer()
                        Text(units.depthText(plunge.depth)).bold()
                        Text(timeText(plunge.duration)).frame(minWidth: 88, alignment: .trailing)
                    }
                    .monospacedDigit()
                    .foregroundStyle(Color.title)
                    HStack(spacing: 4) {
                        if let ratio = plunge.restRatio {
                            if ratio < 2 {
                                Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Color.warn).accessibilityLabel("휴식 부족")
                            }
                            Text("휴식 \(ratio.formatted(.number.precision(.fractionLength(1))))배 ·")
                        }
                        Text("하강 \(speed(plunge.down)) · 상승 \(speed(plunge.up))")
                    }
                    .font(.subheadline)
                    .foregroundStyle(Color.text)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    private func speed(_ value: Double?) -> String {
        value.map { "초당 \(units.depthText($0))" } ?? "-"
    }
}

private struct PhotoRow: View {
    let dive: Dive
    @State private var picked: PhotosPickerItem?
    @State private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if !dive.photos.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 12) {
                        // shortcut: 원본을 그대로 그려요, 사진이 많아 스크롤이 끊기면 작은 사본을 따로 저장하기
                        ForEach(dive.photos.sorted { $0.added < $1.added }) { photo in
                            if let image = UIImage(data: photo.data) {
                                Image(uiImage: image).resizable().scaledToFill()
                                    .frame(width: 160, height: 160).clipShape(.rect(cornerRadius: 20))
                                    .accessibilityLabel("다이브 사진")
                            }
                        }
                    }
                }
            }
            PhotosPicker(selection: $picked, matching: .images) {
                Label("사진 넣기", systemImage: "photo.badge.plus").font(.body.bold()).frame(minHeight: 44)
            }
            if failed { Text("사진을 가져오지 못했어요. 다시 골라 주세요.").font(.subheadline).foregroundStyle(Color.text) }
        }
        .onChange(of: picked) { _, item in
            guard let item else { return }
            Task {
                if let data = try? await item.loadTransferable(type: Data.self) {
                    dive.photos.append(Photo(data: data))
                    failed = false
                } else {
                    failed = true
                }
                picked = nil
            }
        }
    }
}
