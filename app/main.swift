// Deskboard: a borderless window that sits on the desktop, above the wallpaper and
// desktop icons and below every normal window. It shows web/index.html and feeds it
// the JSON printed by `python3 -m deskboard collect` on a timer (board.refresh_seconds).

import Cocoa
import WebKit

final class BoardWindow: NSWindow {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    private var window: BoardWindow!
    private var web: WKWebView!
    private var statusItem: NSStatusItem!
    private var toggleItem: NSMenuItem!
    private var loginItem: NSMenuItem!
    private var timer: Timer?
    private var triageTimer: Timer?
    private var pageLoaded = false
    private var collecting = false
    private var triaging = false
    private var loadedFonts = ""
    // Seconds between runs. The defaults match deskboard/config.py; each collect may change them.
    private var refreshEvery: TimeInterval = 20
    private var triageEvery: TimeInterval = 30 * 60

    private let resources = Bundle.main.resourceURL!
    private let support = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Deskboard")

    func applicationDidFinishLaunching(_ notification: Notification) {
        try? FileManager.default.createDirectory(at: support, withIntermediateDirectories: true)

        let frame = (NSScreen.main ?? NSScreen.screens[0]).visibleFrame
        window = BoardWindow(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
        window.level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopIconWindow)) + 1)
        window.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
        window.isOpaque = true
        window.hasShadow = false
        window.isReleasedWhenClosed = false
        window.backgroundColor = NSColor(srgbRed: 0.106, green: 0.137, blue: 0.188, alpha: 1)

        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "deskboard")
        web = WKWebView(frame: NSRect(origin: .zero, size: frame.size), configuration: config)
        web.autoresizingMask = [.width, .height]
        web.navigationDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        window.contentView = web

        let webDir = resources.appendingPathComponent("web")
        web.loadFileURL(webDir.appendingPathComponent("index.html"), allowingReadAccessTo: webDir)
        window.orderFront(nil)

        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        statusItem.button?.image = NSImage(systemSymbolName: "square.grid.2x2", accessibilityDescription: "Deskboard")
        let menu = NSMenu()
        menu.addItem(withTitle: "Refresh Now", action: #selector(refresh), keyEquivalent: "r").target = self
        menu.addItem(withTitle: "Run Triage Now", action: #selector(triage), keyEquivalent: "t").target = self
        toggleItem = menu.addItem(withTitle: "Hide Board", action: #selector(toggle), keyEquivalent: "h")
        toggleItem.target = self
        loginItem = menu.addItem(withTitle: "Launch at Login", action: #selector(toggleLogin), keyEquivalent: "")
        loginItem.target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Deskboard", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        statusItem.menu = menu
        loginItemCommand("status")

        scheduleRefresh()
        scheduleTriage()
        triage()
        NotificationCenter.default.addObserver(self, selector: #selector(screenChanged),
                                               name: NSApplication.didChangeScreenParametersNotification, object: nil)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        pageLoaded = true
        refresh()
    }

    // Only the bundled page may load in this view; anything else opens in the default browser.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let url = action.request.url, url.isFileURL || url.scheme == "about" {
            decisionHandler(.allow)
        } else {
            if let url = action.request.url, url.scheme == "https", action.navigationType == .linkActivated {
                NSWorkspace.shared.open(url)
            }
            decisionHandler(action.targetFrame?.isMainFrame == false ? .allow : .cancel)
        }
    }

    @objc private func screenChanged() {
        window.setFrame((NSScreen.main ?? NSScreen.screens[0]).visibleFrame, display: true)
    }

    @objc private func toggle() {
        if window.isVisible { window.orderOut(nil) } else { window.orderFront(nil) }
        toggleItem.title = window.isVisible ? "Hide Board" : "Show Board"
    }

    @objc private func refresh() {
        guard pageLoaded, !collecting else { return }
        collecting = true
        let workDir = resources
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            process.arguments = ["python3", "-m", "deskboard", "collect"]
            process.currentDirectoryURL = workDir
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
            env["PYTHONDONTWRITEBYTECODE"] = "1"  // keep __pycache__ out of the app bundle
            process.environment = env
            let out = Pipe()
            process.standardOutput = out
            process.standardError = FileHandle.nullDevice
            var data = Data()
            do {
                try process.run()
                data = out.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
            } catch {
                data = Data()
            }
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.collecting = false
                // Only hand the page something that parses as a JSON object.
                guard let state = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                      let json = String(data: data, encoding: .utf8) else {
                    self.note(["collectorFailed": Date().timeIntervalSince1970])
                    return
                }
                self.applyTimers(state["timers"] as? [String: Any])
                self.applyFonts((state["board"] as? [String: Any])?["fonts"] as? [String: Any])
                self.web.evaluateJavaScript("window.render(\(json))", completionHandler: nil)
            }
        }
    }

    private func scheduleRefresh() {
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: refreshEvery, repeats: true) { [weak self] _ in self?.refresh() }
    }

    private func scheduleTriage() {
        triageTimer?.invalidate()
        triageTimer = Timer.scheduledTimer(withTimeInterval: triageEvery, repeats: true) { [weak self] _ in
            self?.triage()
        }
    }

    // board.refresh_seconds and agent.triage_minutes arrive with every collect, already validated
    // in deskboard/config.py. A timer is rebuilt only when its interval changed, and then counts
    // from now. The floors repeat the config's, so a broken state object cannot make the app spin.
    private func applyTimers(_ timers: [String: Any]?) {
        if let seconds = (timers?["refreshSeconds"] as? NSNumber)?.doubleValue,
           seconds.isFinite, seconds >= 5, seconds != refreshEvery {
            refreshEvery = seconds
            scheduleRefresh()
        }
        if let minutes = (timers?["triageMinutes"] as? NSNumber)?.doubleValue,
           minutes.isFinite, minutes >= 5, minutes * 60 != triageEvery {
            triageEvery = minutes * 60
            scheduleTriage()
        }
    }

    // The page can only read its own folder, so the user's font files (board.sans_font and
    // board.serif_font in config.toml) are read here and handed over as data URLs. Runs again
    // only when the paths change.
    private func applyFonts(_ fonts: [String: Any]?) {
        let types = ["ttf": "font/ttf", "otf": "font/otf", "woff": "font/woff", "woff2": "font/woff2"]
        var urls: [String: String] = [:]
        var key = ""
        for kind in ["sans", "serif"] {
            guard let path = fonts?[kind] as? String, !path.isEmpty else { continue }
            key += kind + "=" + path + ";"
            let file = URL(fileURLWithPath: path)
            guard let type = types[file.pathExtension.lowercased()],
                  let data = try? Data(contentsOf: file), data.count <= 8 * 1024 * 1024 else { continue }
            urls[kind] = "data:\(type);base64,\(data.base64EncodedString())"
        }
        guard key != loadedFonts else { return }
        loadedFonts = key
        if let payload = try? JSONSerialization.data(withJSONObject: urls),
           let json = String(data: payload, encoding: .utf8) {
            web.evaluateJavaScript("window.setFonts(\(json))", completionHandler: nil)
        }
    }

    // Runs the Pi triage agent. The command exits at once unless [agent] is enabled in config.toml,
    // so this does nothing until triage is switched on.
    @objc private func triage() {
        guard !triaging else { return }
        triaging = true
        let workDir = resources
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            process.arguments = ["python3", "-m", "deskboard", "triage"]
            process.currentDirectoryURL = workDir
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
            env["PYTHONDONTWRITEBYTECODE"] = "1"  // keep __pycache__ out of the app bundle
            process.environment = env
            process.standardOutput = FileHandle.nullDevice
            process.standardError = FileHandle.nullDevice
            if (try? process.run()) != nil { process.waitUntilExit() }
            DispatchQueue.main.async {
                self?.triaging = false
                self?.refresh()
            }
        }
    }

    @objc private func toggleLogin() {
        loginItemCommand(loginItem.state == .on ? "off" : "on")
    }

    // Launch at login is a LaunchAgent file that `python3 -m deskboard login-item` writes and
    // removes (see deskboard/login_item.py). The shell only passes on where this copy of the app
    // lives and shows the answer: the tick is on when the file opens this copy.
    private func loginItemCommand(_ action: String) {
        let workDir = resources
        let app = Bundle.main.bundlePath
        DispatchQueue.global(qos: .utility).async { [weak self] in
            var answer = ""
            for step in action == "status" ? ["status"] : [action, "status"] {
                let process = Process()
                process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
                process.arguments = ["python3", "-m", "deskboard", "login-item", step, "--app", app]
                process.currentDirectoryURL = workDir
                var env = ProcessInfo.processInfo.environment
                env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
                env["PYTHONDONTWRITEBYTECODE"] = "1"  // keep __pycache__ out of the app bundle
                process.environment = env
                let out = Pipe()
                process.standardOutput = out
                process.standardError = FileHandle.nullDevice
                answer = ""
                guard (try? process.run()) != nil else { continue }
                let data = out.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                answer = String(data: data, encoding: .utf8) ?? ""
            }
            DispatchQueue.main.async {
                // `status` prints "on", "off" or "elsewhere" (another copy of the app) first.
                self?.loginItem.state = answer.hasPrefix("on") ? .on : .off
            }
        }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any] else { return }
        if let link = body["open"] as? String, let url = URL(string: link), url.scheme == "https" {
            NSWorkspace.shared.open(url)
        }
        if let id = body["openSession"] as? String { openSession(id) }
        if let rendered = body["rendered"] as? [String: Any] {
            var record = rendered
            record["windowNumber"] = window.windowNumber
            note(record)
        }
    }

    // Opens one Claude session in the Claude desktop app, through its claude://resume link. The page
    // sends only a session id: it must parse as a UUID, the link is built here from the parsed value,
    // and it is handed to the Claude app by bundle identifier, never to whatever else claims claude://.
    // Without the Claude app this does nothing.
    private func openSession(_ id: String) {
        guard id.count == 36, let session = UUID(uuidString: id) else { return }
        var link = URLComponents()
        link.scheme = "claude"
        link.host = "resume"
        link.queryItems = [URLQueryItem(name: "session", value: session.uuidString.lowercased())]
        guard let url = link.url,
              let claude = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.anthropic.claudefordesktop")
        else { return }
        NSWorkspace.shared.open([url], withApplicationAt: claude, configuration: NSWorkspace.OpenConfiguration())
    }

    // Leaves a small record of the last render so a broken board can be diagnosed from a terminal.
    private func note(_ record: [String: Any]) {
        if let data = try? JSONSerialization.data(withJSONObject: record, options: [.prettyPrinted]) {
            try? data.write(to: support.appendingPathComponent("last-render.json"))
        }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
