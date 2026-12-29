// swift-tools-version: 6.0
// 계산 로직만 Xcode 없이 테스트하려고 둔 파일. 앱은 DiveLog.xcodeproj로 빌드해요.
import PackageDescription

let package = Package(
    name: "Core",
    targets: [
        .target(name: "Core", path: "Core"),
        .testTarget(name: "CoreTests", dependencies: ["Core"], path: "CoreTests"),
    ]
)
