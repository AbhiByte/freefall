import AppKit
@preconcurrency import ScreenCaptureKit
import SwiftUI
import Vision

struct FoundText: Identifiable {
    let id: Int
    let text: String
    let bounds: CGRect

    // Vision uses a bottom-left origin. SwiftUI uses the top left.
    func frame(in size: CGSize) -> CGRect {
        CGRect(x: bounds.minX * size.width, y: (1 - bounds.maxY) * size.height,
               width: bounds.width * size.width, height: bounds.height * size.height)
    }

    static func read(_ image: CGImage) throws -> [FoundText] {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false
        try VNImageRequestHandler(cgImage: image).perform([request])
        return (request.results ?? []).enumerated().compactMap { i, observation in
            guard let line = observation.topCandidates(1).first else { return nil }
            return FoundText(id: i, text: line.string, bounds: observation.boundingBox)
        }
    }

    @MainActor static func sample() -> CGImage? {
        guard let bitmap = CGContext(data: nil, width: 960, height: 660, bitsPerComponent: 8,
                                     bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                     bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        NSGraphicsContext.saveGraphicsState()
        defer { NSGraphicsContext.restoreGraphicsState() }
        NSGraphicsContext.current = NSGraphicsContext(cgContext: bitmap, flipped: false)
        NSColor.white.setFill()
        NSRect(x: 0, y: 0, width: 960, height: 660).fill()
        let indigo = NSColor(srgbRed: 0.24, green: 0.25, blue: 0.72, alpha: 1)
        let ink = NSColor(srgbRed: 0.10, green: 0.14, blue: 0.22, alpha: 1)
        func line(_ value: String, _ y: CGFloat, _ size: CGFloat, _ color: NSColor, _ x: CGFloat = 60) {
            (value as NSString).draw(at: NSPoint(x: x, y: y), withAttributes: [
                .font: NSFont.systemFont(ofSize: size, weight: .medium), .foregroundColor: color
            ])
        }
        line("FIELDWORK     /     SAMPLE REPORT", 565, 22, indigo)
        line("Quarterly results", 474, 54, ink)
        let rows = [("Q2 revenue", "$14.2M"), ("Q3 revenue", "$15.8M"), ("New accounts", "348")]
        for (i, row) in rows.enumerated() {
            let y = CGFloat(365 - i * 100)
            indigo.withAlphaComponent(0.16).setFill()
            NSRect(x: 60, y: y + 64, width: 840, height: 2).fill()
            line(row.0, y, 32, ink)
            line(row.1, y, 32, indigo, 710)
        }
        line("Next review     /     October 12", 60, 24, ink)
        return bitmap.makeImage()
    }
}

@MainActor
final class WindowFinder: NSObject, ObservableObject, SCContentSharingPickerObserver {
    enum Phase: Equatable {
        case idle, picking, capturing, reading, ready, failed(String)
    }
    @Published private(set) var phase = Phase.idle
    @Published private(set) var image: CGImage?
    @Published private(set) var lines: [FoundText] = []
    @Published private(set) var isSample = false
    @Published var query = "" {
        didSet { selection = nil }
    }
    @Published var selection: Int? {
        didSet { copied = false }
    }
    @Published private(set) var copied = false
    private var generation = UUID()
    private var observing = false

    var matches: [FoundText] {
        let term = query.trimmingCharacters(in: .whitespacesAndNewlines)
        return term.isEmpty ? lines : lines.filter { $0.text.localizedStandardContains(term) }
    }

    var selected: FoundText? {
        let rows = matches
        return rows.first { $0.id == selection } ?? rows.first
    }

    func copyLine() {
        guard let selected else { return }
        NSPasteboard.general.clearContents()
        copied = NSPasteboard.general.setString(selected.text, forType: .string)
    }

    func clear() {
        generation = UUID()
        stopPicking()
        image = nil
        lines = []
        query = ""
        isSample = false
        phase = .idle
    }

    func sample() {
        clear()
        isSample = true
        query = "revenue"
        guard let page = FoundText.sample() else { phase = .failed("Could not draw the sample."); return }
        read(page)
    }

    func pick() {
        clear()
        phase = .picking
        var config = SCContentSharingPickerConfiguration()
        config.allowedPickerModes = [.singleWindow]
        if let id = Bundle.main.bundleIdentifier { config.excludedBundleIDs = [id] }
        let picker = SCContentSharingPicker.shared
        picker.defaultConfiguration = config
        picker.add(self)
        observing = true
        picker.isActive = true
        picker.present(using: .window)
    }

    private func stopPicking() {
        guard observing else { return }
        observing = false
        let picker = SCContentSharingPicker.shared
        picker.remove(self)
        picker.isActive = false
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) {
        DispatchQueue.main.async { [weak self] in
            guard let self, self.phase == .picking else { return }
            self.clear()
        }
    }

    nonisolated func contentSharingPickerStartDidFailWithError(_ error: Error) {
        DispatchQueue.main.async { [weak self] in
            guard let self, self.phase == .picking else { return }
            self.clear()
            self.phase = .failed(error.localizedDescription)
        }
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didUpdateWith filter: SCContentFilter,
                                          for stream: SCStream?) {
        DispatchQueue.main.async { [weak self] in
            guard let self, self.phase == .picking else { return }
            self.capture(filter)
        }
    }

    private func capture(_ filter: SCContentFilter) {
        let size = filter.contentRect.size
        guard filter.style == .window, size.width > 0, size.height > 0 else {
            clear()
            phase = .failed("Choose a single visible window.")
            return
        }
        phase = .capturing
        let token = generation
        let config = SCStreamConfiguration()
        let scale = min(CGFloat(filter.pointPixelScale), 3200 / max(size.width, size.height))
        config.width = max(1, Int(size.width * scale))
        config.height = max(1, Int(size.height * scale))
        config.showsCursor = false
        SCScreenshotManager.captureImage(contentFilter: filter, configuration: config) { [weak self] snapshot, error in
            DispatchQueue.main.async {
                guard let self, self.generation == token else { return }
                self.stopPicking()
                guard let snapshot else {
                    self.phase = .failed(error?.localizedDescription ?? "Could not capture the window.")
                    return
                }
                self.read(snapshot)
            }
        }
    }

    private func read(_ snapshot: CGImage) {
        image = snapshot
        phase = .reading
        let token = generation
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let result = Result { try FoundText.read(snapshot) }
            DispatchQueue.main.async {
                guard let self, self.generation == token else { return }
                switch result {
                case .success(let lines):
                    self.lines = lines
                    self.phase = .ready
                case .failure(let error):
                    self.phase = .failed(error.localizedDescription)
                }
            }
        }
    }
}

struct WindowFinderView: View {
    @ObservedObject var model: WindowFinder
    let onboarded: Bool
    let start: () -> Void

    var body: some View {
        let rows = model.matches
        let selectedID = model.selected?.id
        VStack(spacing: 0) {
            HStack(spacing: 14) {
                Image(systemName: "text.viewfinder").font(.title).foregroundStyle(.indigo)
                VStack(alignment: .leading, spacing: 3) {
                    Text("Find text in a window").font(.title2.bold())
                    Text("One snapshot · Processed on this Mac").foregroundStyle(.secondary)
                }
                Spacer()
                Button("Sample report", action: model.sample)
                Button("Choose window…", action: model.pick).buttonStyle(.borderedProminent)
                    .disabled(model.phase == .picking || model.phase == .capturing)
            }.padding(20)
            Divider()
            HStack(spacing: 0) {
                VStack(alignment: .leading, spacing: 12) {
                    HStack {
                        Text(model.isSample ? "Sample report" : "Window snapshot").font(.headline)
                        Spacer()
                        Button("Clear", action: model.clear).disabled(model.phase == .idle)
                    }
                    preview.frame(maxWidth: .infinity, maxHeight: .infinity)
                }.padding(20).background(Color.primary.opacity(0.035))
                Divider()
                VStack(alignment: .leading, spacing: 12) {
                    TextField("Search recognized text", text: $model.query)
                        .textFieldStyle(.roundedBorder).controlSize(.large)
                    Text(rows.count == 1 ? "1 matching line" : "\(rows.count) matching lines").font(.subheadline).foregroundStyle(.secondary)
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 4) {
                            ForEach(rows) { row in
                                let active = row.id == selectedID
                                Button { model.selection = row.id } label: {
                                    Text(row.text).multilineTextAlignment(.leading)
                                        .frame(maxWidth: .infinity, alignment: .leading).padding(10)
                                        .background(.indigo.opacity(active ? 0.16 : 0), in: RoundedRectangle(cornerRadius: 7))
                                        .contentShape(Rectangle())
                                }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
                            }
                            if model.phase == .ready && rows.isEmpty {
                                Text(model.lines.isEmpty ? "No text found. Try a larger window." : "Try a different search.")
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                    Divider()
                    Button(model.copied ? "Copied" : "Copy selected line", action: model.copyLine)
                        .disabled(selectedID == nil)
                }.padding(18).frame(width: 284)
            }
            Divider()
            HStack {
                Label("Assistant paused", systemImage: "pause.circle.fill").foregroundStyle(.secondary)
                Spacer()
                Text("Continuing clears this snapshot.").font(.caption).foregroundStyle(.secondary)
                Button(onboarded ? "Resume assistant" : "Set up assistant", action: start)
            }.padding(16)
        }.frame(minWidth: 760, minHeight: 470)
        .background(Color(nsColor: .windowBackgroundColor))
    }

    @ViewBuilder var preview: some View {
        switch model.phase {
        case .picking: Text("Select a window in the macOS picker.")
        case .capturing, .reading: ProgressView("Reading on this Mac…")
        case .failed(let reason): Text(reason).foregroundStyle(.secondary)
        case .idle: Text("Choose a window or try the sample report.").foregroundStyle(.secondary)
        case .ready:
            if let image = model.image {
                Image(decorative: image, scale: 1).resizable().scaledToFit()
                    .overlay {
                        GeometryReader { geometry in
                            if let row = model.selected {
                                let box = row.frame(in: geometry.size)
                                RoundedRectangle(cornerRadius: 4)
                                    .fill(.yellow.opacity(0.3))
                                    .stroke(.orange, lineWidth: 2)
                                    .frame(width: box.width + 8, height: box.height + 6)
                                    .position(x: box.midX, y: box.midY)
                            }
                        }
                    }.shadow(color: .black.opacity(0.1), radius: 6, y: 3)
            }
        }
    }
}
