import CoreLocation
import Foundation
import SwiftData

enum Mode: String, Codable, CaseIterable, Identifiable {
    case scuba, free, snorkel

    var id: Self { self }

    var name: String {
        switch self {
        case .scuba: "스쿠버"
        case .free: "프리다이빙"
        case .snorkel: "스노클링"
        }
    }

    /// 스쿠버는 공기통 하나를 한 깡으로 세요.
    func count(_ n: Int) -> String { self == .scuba ? "\(n)깡" : "\(n)번" }
}

/// 다이브 하나. 단위는 초, m, ℃, L, bar
@Model final class Dive {
    @Attribute(.unique) var id: UUID
    var mode: Mode
    var start: Date
    var duration: Double
    var maxDepth: Double
    var averageDepth: Double?
    /// 가장 찬 수온
    var temperature: Double?
    /// 프리다이빙에서 가장 오래 잠수한 시간
    var longest: Double?
    var place: String
    var latitude: Double?
    var longitude: Double?
    var tankLiters: Double?
    var tankStart: Double?
    var tankEnd: Double?
    var note: String
    /// `[Sample]`의 JSON. 목록과 추이 그래프는 위의 요약값만 읽어요.
    @Attribute(.externalStorage) var log: Data?
    @Relationship(deleteRule: .cascade) var photos: [Photo]

    init(mode: Mode, start: Date, duration: Double, maxDepth: Double, place: String) {
        id = UUID()
        self.mode = mode
        self.start = start
        self.duration = duration
        self.maxDepth = maxDepth
        self.place = place
        note = ""
        photos = []
    }
}

@Model final class Photo {
    @Attribute(.externalStorage) var data: Data
    var added: Date

    init(data: Data) {
        self.data = data
        added = .now
    }
}

extension Dive {
    var samples: [Sample] {
        log.flatMap { try? JSONDecoder().decode([Sample].self, from: $0) } ?? []
    }

    var tank: Tank? {
        guard let tankLiters, let tankStart, let tankEnd else { return nil }
        return Tank(liters: tankLiters, start: tankStart, end: tankEnd)
    }

    /// 분당 호흡량(L/분). 탱크 압력과 평균 수심이 모두 있어야 나와요.
    var air: Double? {
        guard let averageDepth else { return nil }
        return tank?.perMinute(minutes: duration / 60, averageDepth: averageDepth)
    }

    var coordinate: CLLocationCoordinate2D? {
        guard let latitude, let longitude else { return nil }
        return CLLocationCoordinate2D(latitude: latitude, longitude: longitude)
    }

    var placeName: String { place.isEmpty ? "장소 없음" : place }

    var dayText: String { start.formatted(.dateTime.month().day()) }
}
