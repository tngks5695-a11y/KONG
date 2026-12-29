import SwiftUI

extension Color {
    static let brand = Color(light: 0x3182F6, dark: 0x5B9DFB)
    /// 흰 글자를 얹는 면은 어두운 화면에서도 밝히지 않아요.
    static let button = Color(light: 0x3182F6, dark: 0x3182F6)
    static let delete = Color(light: 0xF04452, dark: 0xF04452)
    static let title = Color(light: 0x191F28, dark: 0xF2F4F6)
    static let text = Color(light: 0x4E5968, dark: 0xC3C9D1)
    /// 흰 배경 위에서만 써요. 회색 면 위에서는 대비가 모자라서(4.19:1) `text`를 써요.
    static let sub = Color(light: 0x6B7684, dark: 0x9BA3AE)
    static let ground = Color(light: 0xFFFFFF, dark: 0x101114)
    static let panel = Color(light: 0xF2F4F6, dark: 0x1D1F24)
    /// 흰 배경 대비가 3.71:1이라 굵은 글자와 아이콘에만 써요.
    static let warn = Color(light: 0xF04452, dark: 0xFF6B76)

    private init(light: UInt32, dark: UInt32) {
        self.init(uiColor: UIColor { traits in
            let hex = traits.userInterfaceStyle == .dark ? dark : light
            return UIColor(
                red: CGFloat(hex >> 16 & 0xFF) / 255,
                green: CGFloat(hex >> 8 & 0xFF) / 255,
                blue: CGFloat(hex & 0xFF) / 255,
                alpha: 1
            )
        })
    }
}

private struct ScaledBold: ViewModifier {
    @ScaledMetric private var size: CGFloat

    init(_ size: CGFloat, relativeTo style: Font.TextStyle) {
        _size = ScaledMetric(wrappedValue: size, relativeTo: style)
    }

    func body(content: Content) -> some View {
        content.font(.system(size: size, weight: .bold)).monospacedDigit().foregroundStyle(Color.title)
    }
}

extension View {
    /// 큰 제목 26 Bold. 글자 크기 설정을 따라 커져요.
    func titleFont() -> some View {
        modifier(ScaledBold(26, relativeTo: .title))
    }

    /// 화면에서 가장 중요한 숫자 하나
    func heroFont() -> some View {
        modifier(ScaledBold(52, relativeTo: .largeTitle)).lineLimit(1).minimumScaleFactor(0.5)
    }

    /// 탭 화면 맨 위에 남는 부분. 내용을 올려도 시계와 겹치지 않아요.
    func topBar(@ViewBuilder content: () -> some View) -> some View {
        safeAreaInset(edge: .top, spacing: 0) {
            content()
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 20)
                .padding(.vertical, 8)
                .background(Color.ground)
        }
        .toolbarVisibility(.hidden, for: .navigationBar)
    }

    /// 그래프와 지도 안의 글자는 이보다 커지면 그림을 가려요. 같은 값을 바깥 글자로도 보여줘요.
    func plotText() -> some View {
        dynamicTypeSize(...DynamicTypeSize.xxxLarge)
    }

    /// 저장 버튼을 눌렀는데 저장되지 않았을 때
    func saveFailedAlert(_ failed: Binding<Bool>) -> some View {
        alert("저장하지 못했어요", isPresented: failed) {
            Button("돌아가기") {}
        } message: {
            Text("iPhone 저장 공간이 남았는지 보고 다시 눌러 주세요.")
        }
    }

    /// 화면 아래에 고정하는 주요 버튼. 한 화면에 하나만 써요.
    func bottomButton(_ title: String, disabled: Bool = false, action: @escaping () -> Void) -> some View {
        safeAreaInset(edge: .bottom, spacing: 0) {
            Button(title, action: action)
                .buttonStyle(BigButtonStyle())
                .disabled(disabled)
                .padding(.horizontal, 20)
                .padding(.vertical, 12)
                .background(Color.ground)
        }
    }
}

private struct BigButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.body.bold())
            .multilineTextAlignment(.center)
            .foregroundStyle(.white)
            .padding(8)
            .frame(maxWidth: .infinity, minHeight: 56)
            .background(Color.button, in: .rect(cornerRadius: 16))
            .opacity(isEnabled ? (configuration.isPressed ? 0.8 : 1) : 0.4)
    }
}

/// 선이나 그림자 대신 내용을 묶는 회색 면
struct Panel<Content: View>: View {
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) { content }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(20)
            .background(Color.panel, in: .rect(cornerRadius: 20))
    }
}

/// 글자를 쓰는 회색 면. 글자 칸은 얇아서, 면 어디를 눌러도 쓸 수 있게 해요.
struct FieldPanel<Content: View>: View {
    @ViewBuilder var content: (FocusState<Bool>.Binding) -> Content
    @FocusState private var typing: Bool

    var body: some View {
        Panel { content($typing) }.onTapGesture { typing = true }
    }
}

/// 작은 설명, 큰 숫자, 덧붙이는 말
struct Figure: View {
    let label: String
    let value: String
    var note: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label).font(.subheadline).foregroundStyle(Color.text)
            Text(value).font(.title2.bold()).monospacedDigit().foregroundStyle(Color.title)
            if let note {
                Text(note).font(.subheadline).foregroundStyle(Color.text)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// 작은 설명과 숫자를 두 칸씩 놓아요. 글자가 아주 크면 한 칸씩이에요.
struct FigureGrid: View {
    let figures: [(String, String)]
    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        let columns = Array(repeating: GridItem(.flexible(), spacing: 12, alignment: .top), count: textSize.isAccessibilitySize ? 1 : 2)
        LazyVGrid(columns: columns, spacing: 12) {
            ForEach(figures, id: \.0) { figure in
                Panel { Figure(label: figure.0, value: figure.1) }
            }
        }
    }
}

/// 누르면 다음 화면으로 가는 회색 면
struct PanelLink<Destination: View, Content: View>: View {
    @ViewBuilder var destination: Destination
    @ViewBuilder var content: Content

    var body: some View {
        NavigationLink {
            destination
        } label: {
            Panel {
                HStack {
                    content
                    Spacer(minLength: 8)
                    Image(systemName: "chevron.right").font(.subheadline.bold()).foregroundStyle(Color.text)
                }
            }
        }
        .buttonStyle(.plain)
    }
}

/// 저장은 늘 m, ℃, bar, L로 하고 보여줄 때만 바꿔요.
struct Units {
    var imperial = false

    func depth(_ m: Double) -> Double { imperial ? m * 3.28084 : m }
    func temperature(_ c: Double) -> Double { imperial ? c * 1.8 + 32 : c }
    func celsius(_ shown: Double) -> Double { imperial ? (shown - 32) / 1.8 : shown }
    func pressure(_ bar: Double) -> Double { imperial ? bar * 14.5038 : bar }
    func air(_ liters: Double) -> Double { imperial ? liters * 0.0353147 : liters }

    var depthUnit: String { imperial ? "ft" : "m" }
    var temperatureUnit: String { imperial ? "℉" : "℃" }
    var pressureUnit: String { imperial ? "psi" : "bar" }
    var airUnit: String { imperial ? "cu ft" : "L" }

    func depthText(_ m: Double) -> String { number(depth(m), imperial ? 0 : 1) + depthUnit }
    func temperatureText(_ c: Double) -> String { number(temperature(c), imperial ? 0 : 1) + temperatureUnit }
    func pressureText(_ bar: Double) -> String { number(pressure(bar), 0) + pressureUnit }
    func airText(_ liters: Double) -> String { number(air(liters), imperial ? 2 : 1) + airUnit }

    private func number(_ value: Double, _ digits: Int) -> String {
        value.formatted(.number.precision(.fractionLength(digits)))
    }
}

extension EnvironmentValues {
    @Entry var units = Units()
}

/// "1분 52초", "42분", "1시간 12분"
func timeText(_ seconds: Double) -> String {
    let units: Set<Duration.UnitsFormatStyle.Unit> = seconds < 600 ? [.minutes, .seconds] : [.hours, .minutes]
    return Duration.seconds(seconds.rounded()).formatted(.units(allowed: units, width: .abbreviated))
}
