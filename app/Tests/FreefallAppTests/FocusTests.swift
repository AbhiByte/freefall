import Foundation
import Testing
@testable import FreefallApp
@testable import FreefallClient
@testable import FreefallCore

@MainActor struct FocusTests {
    @Test func localModelChoosesNoKeysOrCloudVoice() {
        let state = onboardingState()
        state.applyBrainSettings = {}
        state.voiceEngine = .openai
        state.mode = .background
        state.chooseModel(BrainLaunch.mlxName)
        #expect(state.brainProviderSpec == "mlx:qwen3-vl-4b")
        #expect(state.brainArguments.contains("parakeet:v3"))
        #expect(state.selectedLive == state.brainProviderSpec)
        #expect(state.brainAccounts.isEmpty)
        #expect(state.speechSettings.engine == .system)
        #expect(state.recipients(includeLive: true).isEmpty)
        #expect(state.mode == .dryRun)
        #expect(Disclosure.recipient(spec: state.providerSpec) == nil)
    }

    @Test func localModelRefusesRemoteBrainAndMismatchedSession() {
        let state = onboardingState()
        state.applyBrainSettings = {}
        state.chooseModel(BrainLaunch.mlxName)
        state.brainURL = "wss://example.com/v1/session"
        state.connect()
        #expect(state.session == nil && state.brainNote?.contains("local brain") == true)
        let session = ClientSession(config: SessionConfig())
        state.session = session
        state.wire(session)
        session.events.connected(SessionCreated(session: "wrong", provider: "other", decider: "local", voice_local: true))
        #expect(state.session == nil && session.stopped)
    }

    @Test func newProfileStartsInDryRun() {
        #expect(onboardingState().mode == .dryRun)
    }

    @Test func sampleRecognizesBothRowsAndConvertsCoordinates() throws {
        let page = try #require(FoundText.sample())
        let rows = try FoundText.read(page).filter { $0.text.localizedStandardContains("revenue") }
        #expect(rows.count == 2)
        let row = FoundText(id: 0, text: "", bounds: CGRect(x: 0.25, y: 0.5, width: 0.5, height: 0.25))
        #expect(row.frame(in: CGSize(width: 200, height: 100)) == CGRect(x: 50, y: 25, width: 100, height: 25))
    }

    @Test func searchSelectionTracksTheCurrentQueryAndClears() async throws {
        let model = WindowFinder()
        model.sample()
        let deadline = ContinuousClock.now + .seconds(12)
        while model.phase == .reading && ContinuousClock.now < deadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        try #require(model.phase == .ready && model.matches.count == 2)
        let second = model.matches[1]
        #expect(model.selected?.id == model.matches[0].id)
        model.selection = second.id
        #expect(model.selected?.id == second.id)
        model.query = "  REVENUE "
        #expect(model.selected?.id == model.matches[0].id)
        model.query = "missing term"
        #expect(model.matches.isEmpty && model.selected == nil)
        model.clear()
        #expect(model.image == nil && model.query.isEmpty && model.lines.isEmpty && model.selection == nil)
    }

    @Test func clearInvalidatesInFlightRecognition() async throws {
        let model = WindowFinder()
        model.sample()
        #expect(model.phase == .reading)
        model.clear()
        try await Task.sleep(for: .milliseconds(450))
        #expect(model.phase == .idle && model.image == nil && model.lines.isEmpty && model.query.isEmpty)
    }

    @Test func physicalTakeoverInDriveDisconnectsAndIgnoresLateEvents() {
        let state = onboardingState()
        state.quietSessions = true
        var config = SessionConfig()
        config.mode = .drive
        config.captureEnabled = false
        let session = ClientSession(config: config)
        state.session = session
        state.wire(session)
        let planning = Envelope(type: EventType.labelUpdated, ts: 0, data: ["label": "Thinking"])
        session.userInput(.interrupt)
        #expect(!state.privacyPaused)
        session.handle(planning)
        session.userInput(.interrupt)
        #expect(state.privacyPaused && state.session == nil && session.stopped)
        session.handle(planning)
        #expect(state.label == .paused && !session.acceptsTakeover)
    }

    @Test func pauseInvalidatesLateStartupAndOnlyStopsCurrentTasks() {
        let state = onboardingState()
        state.quietSessions = true
        state.autoStartBrain = true
        var finish: ((BrainProcess.Outcome) -> Void)?
        state.ensureBrain = { _, done in finish = done }
        state.connect()
        #expect(finish != nil && state.status == .connecting)
        state.brainSession = "new"
        state.tasks = [("new/1", "active"), ("new/2", "queued"), ("new/3", "done"), ("old/1", "active")]
            .map { TaskRecord(id: $0.0, run: $0.0, title: "Task", state: $0.1, started: Date(), mode: "dry-run") }
        state.pauseForPrivacy()
        finish?(.started)
        #expect(state.status == .off && state.session == nil)
        #expect(state.tasks.map(\.state) == ["stopped", "stopped", "done", "active"])
    }

    @Test func oldSessionCannotPauseReplacement() {
        let state = onboardingState()
        let old = ClientSession(config: SessionConfig())
        state.wire(old)
        state.session = ClientSession(config: SessionConfig())
        old.events.takeover()
        #expect(!state.privacyPaused)
    }
}
