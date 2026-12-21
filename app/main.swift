// Deskboard: a borderless window that sits on the desktop, above the wallpaper and
// desktop icons and below every normal window. It shows web/index.html and feeds it
// the JSON printed by `python3 -m deskboard collect` on a timer (board.refresh_seconds).

import Cocoa
import UserNotifications
import WebKit

final class BoardWindow: NSWindow {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate,
                         UNUserNotificationCenterDelegate {
    private var window: BoardWindow!
    private var web: WKWebView!
    private var statusItem: NSStatusItem!
    private var toggleItem: NSMenuItem!
    private var loginItem: NSMenuItem!
    // The display the board was put on, by its number. After a screen is turned or the displays are rearranged the
    // window's old frame can lie mostly on another one, and NSScreen.main is whichever has the keyboard, so neither
    // says where the board belongs.
    private var display: CGDirectDisplayID = 0
    private var timer: Timer?
    private var triageTimer: Timer?
    private var pageLoaded = false
    private var collecting = false
    private var collectAgain = false
    private var triaging = false
    private var noting = false
    private var lastNoteTry = Date.distantPast
    private var loadedFonts = ""
    // The items a brief is being made for, so a second click does not start a second agent.
    private var briefing = Set<String>()
    // Whether a hand-off is being started, so a second click does not open a second terminal.
    private var handingOff = false
    // Seconds between runs. The defaults match deskboard/config.py; each collect may change them.
    private var refreshEvery: TimeInterval = 20
    private var triageEvery: TimeInterval = 30 * 60
    // Waits already announced, by the key the state gave them. Kept across launches, so a
    // restart does not announce a wait a second time.
    private var notified = UserDefaults.standard.stringArray(forKey: "notifiedWaits") ?? []
    // What macOS said the last time a notification was wanted; written to last-render.json.
    private var notifyStatus = "off"

    private let resources = Bundle.main.resourceURL!
    private let support = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Deskboard")

    func applicationDidFinishLaunching(_ notification: Notification) {
        try? FileManager.default.createDirectory(at: support, withIntermediateDirectories: true)

        // With no display connected yet, a frame to start from; screenChanged places the board when one comes.
        let screen = NSScreen.main ?? NSScreen.screens.first
        display = screen.map(Self.number) ?? 0
        let frame = screen?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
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
        menu.addItem(withTitle: "Write End-of-Day Note Now", action: #selector(noteNow), keyEquivalent: "").target = self
        toggleItem = menu.addItem(withTitle: "Hide Board", action: #selector(toggle), keyEquivalent: "h")
        toggleItem.target = self
        menu.addItem(withTitle: "Refit to Screen", action: #selector(refit), keyEquivalent: "").target = self
        loginItem = menu.addItem(withTitle: "Launch at Login", action: #selector(toggleLogin), keyEquivalent: "")
        loginItem.target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Deskboard", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        statusItem.menu = menu
        loginItemCommand("status")

        // Set at launch, so a click on a notification that starts the app still reaches it.
        notificationCenter?.delegate = self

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

    private static func number(of screen: NSScreen) -> CGDirectDisplayID {
        (screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value ?? 0
    }

    // Fill the board's own screen: the display it was put on, or the one with the menu bar while that display is
    // away. The page hears the new size as a resize and lays itself out for it, stacked on a screen taller than wide.
    private func fitToScreen() {
        guard let screen = NSScreen.screens.first(where: { Self.number(of: $0) == display }) ?? NSScreen.screens.first
        else { return }  // no display is connected
        window.setFrame(screen.visibleFrame, display: true)
    }

    // A display was turned, resized, plugged in or taken away.
    @objc private func screenChanged() {
        fitToScreen()
        // And once more a moment later, in case the Dock or the menu bar had not taken its new place yet.
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in self?.fitToScreen() }
    }

    // "Refit to Screen" in the menu, for a board that did not follow a change by itself: the window is fitted to
    // its screen again, and the page lays itself out again even if the window's size did not change.
    @objc private func refit() {
        fitToScreen()
        if pageLoaded { web.evaluateJavaScript("window.refit && window.refit()", completionHandler: nil) }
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
                // Something changed while this collect ran, so its answer is already old.
                if self.collectAgain {
                    self.collectAgain = false
                    self.refresh()
                    return
                }
                // Only hand the page something that parses as a JSON object.
                guard let state = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                      let json = String(data: data, encoding: .utf8) else {
                    self.note(["collectorFailed": Date().timeIntervalSince1970])
                    return
                }
                let timers = state["timers"] as? [String: Any]
                self.applyTimers(timers)
                // The collector says when today's note is due (agent.note_time has passed and none is
                // written). Tried at most every ten minutes, so a note that cannot be written is not
                // a model run on every refresh.
                if (timers?["noteDue"] as? Bool) == true, Date().timeIntervalSince(self.lastNoteTry) >= 600 {
                    self.lastNoteTry = Date()
                    self.endOfDayNote("write")
                }
                self.applyFonts((state["board"] as? [String: Any])?["fonts"] as? [String: Any])
                self.applyNotifications(state["notify"] as? [[String: Any]])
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

    // UNUserNotificationCenter needs an app bundle with an identifier and raises without one,
    // which is the case when the binary is run outside Deskboard.app.
    private var notificationCenter: UNUserNotificationCenter? {
        Bundle.main.bundleIdentifier == nil ? nil : UNUserNotificationCenter.current()
    }

    // Posts one notification for each wait the state names (board.notify in config.toml; the
    // list is null while that is off). Which sessions are due, and the words, are decided in
    // deskboard/board.py. The shell adds only the memory: a key is posted once, ever. macOS asks
    // for permission the first time the list is not null, so the question comes when the
    // setting is turned on and not an hour later. No sound: the banner is interruption enough.
    private func applyNotifications(_ items: [[String: Any]]?) {
        guard let items = items else { notifyStatus = "off"; return }
        guard let center = notificationCenter else { notifyStatus = "unavailable: not an app bundle"; return }
        center.requestAuthorization(options: [.alert]) { [weak self] granted, error in
            DispatchQueue.main.async {
                guard let self = self else { return }
                // Not allowed is not remembered as announced: a wait still due when the user
                // allows notifications in System Settings is announced then.
                guard granted else {
                    self.notifyStatus = "not allowed" + (error.map { ": \($0.localizedDescription)" } ?? "")
                    return
                }
                self.notifyStatus = "allowed"
                for item in items {
                    guard let key = item["key"] as? String, !key.isEmpty, !self.notified.contains(key),
                          let title = item["title"] as? String else { continue }
                    let content = UNMutableNotificationContent()
                    content.title = title
                    content.body = item["body"] as? String ?? ""
                    content.userInfo = ["session": item["session"] as? String ?? "",
                                        "app": item["app"] as? String ?? "",
                                        "url": item["url"] as? String ?? ""]
                    self.notified = Array((self.notified + [key]).suffix(500))
                    UserDefaults.standard.set(self.notified, forKey: "notifiedWaits")
                    center.add(UNNotificationRequest(identifier: key, content: content, trigger: nil)) { error in
                        guard let error = error else { return }
                        DispatchQueue.main.async { self.notifyStatus = "failed: \(error.localizedDescription)" }
                    }
                }
            }
        }
    }

    // Deskboard never has a window in front, but as the app that posted it is asked anyway.
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) {
        done([.banner, .list])
    }

    // A click opens what the board's Open button opens: the session in its own app, or
    // else its https link. Both go through the same checks as a click on the page. A
    // notification posted before sessions named their app has none, and was Claude's.
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler done: @escaping () -> Void) {
        let info = response.notification.request.content.userInfo
        if response.actionIdentifier == UNNotificationDefaultActionIdentifier {
            if let id = info["session"] as? String, !id.isEmpty {
                openSession(id, in: info["app"] as? String ?? "claude")
            } else if let link = info["url"] as? String, let url = URL(string: link), url.scheme == "https" {
                NSWorkspace.shared.open(url)
            }
        }
        done()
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

    @objc private func noteNow() { endOfDayNote("now") }

    // Runs `python3 -m deskboard note <action>`: "write" and "now" write today's end-of-day note,
    // "dismiss" takes yesterday's off the board. The action is always one of the words written in
    // this file, never text from the page, and the next refresh shows the result.
    private func endOfDayNote(_ action: String) {
        // A dismissal is a file write and must not be lost behind a note that is being written.
        let writing = action != "dismiss"
        guard !(writing && noting) else { return }
        if writing { noting = true }
        let workDir = resources
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            process.arguments = ["python3", "-m", "deskboard", "note", action]
            process.currentDirectoryURL = workDir
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
            env["PYTHONDONTWRITEBYTECODE"] = "1"  // keep __pycache__ out of the app bundle
            process.environment = env
            process.standardOutput = FileHandle.nullDevice
            process.standardError = FileHandle.nullDevice
            if (try? process.run()) != nil { process.waitUntilExit() }
            DispatchQueue.main.async {
                if writing { self?.noting = false }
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
        if let id = body["openSession"] as? String, let app = body["app"] as? String { openSession(id, in: app) }
        if (body["dismissNote"] as? Bool) == true { endOfDayNote("dismiss") }
        if let id = body["brief"] as? String { brief(id) }
        if let item = body["snooze"] as? [String: Any] { setAside(item) }
        if body["bringBack"] as? Bool == true { change(["snooze", "clear"]) }
        if let item = body["acted"] as? [String: Any] { acted(item) }
        if let key = body["looked"] as? String { looked(key) }
        if let id = body["handOff"] as? String { showHandOff(id, "--json") }
        if let id = body["sentPrompt"] as? String { showHandOff(id, "--sent") }
        if let id = body["seeResult"] as? String { showHandOff(id, "--result") }
        if let item = body["closeResult"] as? [String: Any] { closeResult(item) }
        if let post = body["postResult"] as? [String: Any] { postResult(post) }
        if let start = body["startHandOff"] as? [String: Any] { startHandOff(start) }
        if let rendered = body["rendered"] as? [String: Any] {
            var record = rendered
            record["windowNumber"] = window.windowNumber
            record["notifications"] = notifyStatus
            note(record)
        }
    }

    // Opens one session in the desktop app it belongs to: a Claude session through claude://resume
    // in the Claude app, a Copilot session through ghapp://sessions/<id> in the GitHub Copilot app.
    // The page sends only a session id and one of those two names. The id must parse as a UUID, the
    // link is built here from the parsed value, and it is handed to that app by bundle identifier,
    // never to whatever else claims the scheme. Any other name, or a missing app, does nothing.
    private func openSession(_ id: String, in app: String) {
        guard id.count == 36, let session = UUID(uuidString: id) else { return }
        let name = session.uuidString.lowercased()
        var link = URLComponents()
        let bundle: String
        switch app {
        case "claude":
            link.scheme = "claude"
            link.host = "resume"
            link.queryItems = [URLQueryItem(name: "session", value: name)]
            bundle = "com.anthropic.claudefordesktop"
        case "copilot":
            link.scheme = "ghapp"
            link.host = "sessions"
            link.path = "/" + name
            bundle = "com.github.githubapp"
        default:
            return
        }
        guard let url = link.url,
              let owner = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundle)
        else { return }
        NSWorkspace.shared.open([url], withApplicationAt: owner, configuration: NSWorkspace.OpenConfiguration())
    }

    // "What is this?" on a Needs you item. The page sends only the item's id, which must be the
    // sixteen hex digits board.item_id makes; `python3 -m deskboard brief --item <id>` finds the
    // item itself, runs the agent (or reads the brief it kept) and prints {id, status, text}.
    // The page is always answered, so it never waits forever, and only with those three fields.
    private func brief(_ id: String) {
        let hex = Set("0123456789abcdef")
        guard id.count == 16, id.allSatisfy({ hex.contains($0) }), !briefing.contains(id) else { return }
        briefing.insert(id)
        let workDir = resources
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            process.arguments = ["python3", "-m", "deskboard", "brief", "--item", id]
            process.currentDirectoryURL = workDir
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
            env["PYTHONDONTWRITEBYTECODE"] = "1"  // keep __pycache__ out of the app bundle
            process.environment = env
            let out = Pipe()
            process.standardOutput = out
            process.standardError = FileHandle.nullDevice
            var data = Data()
            if (try? process.run()) != nil {
                data = out.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
            }
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.briefing.remove(id)
                let found = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
                var answer: [String: Any] = ["id": id, "status": "error", "text": ""]
                if found?["id"] as? String == id, let status = found?["status"] as? String {
                    answer["status"] = status
                    answer["text"] = found?["text"] as? String ?? ""
                }
                if let payload = try? JSONSerialization.data(withJSONObject: answer),
                   let json = String(data: payload, encoding: .utf8) {
                    self.web.evaluateJavaScript("window.showBrief(\(json))", completionHandler: nil)
                }
            }
        }
    }

    // "1 h", "Tomorrow" or "Dismiss" on a Needs you item. The page names the item by the id and mark the
    // state gave it; both must be 16 lowercase hex digits and the choice one of three words, so nothing
    // else can reach the command line. `python3 -m deskboard snooze` checks them again and writes the file.
    private func setAside(_ item: [String: Any]) {
        let hex = Set("0123456789abcdef")
        guard let id = item["id"] as? String, let mark = item["mark"] as? String, let how = item["how"] as? String,
              id.count == 16, mark.count == 16, id.allSatisfy(hex.contains), mark.allSatisfy(hex.contains),
              ["hour", "tomorrow", "dismiss"].contains(how) else { return }
        change(["snooze", how, id, mark])
    }

    // What the board hands out to name an item, a mark or a finished session: 16 lowercase hex digits.
    private func isToken(_ text: String) -> Bool {
        let hex = Set("0123456789abcdef")
        return text.count == 16 && text.allSatisfy(hex.contains)
    }

    // An item's own button was used. The page names the item by the id and mark the state gave it, and
    // nothing else reaches the command line. `python3 -m deskboard journal opened` checks both again and
    // marks the item's line in the journal, so the next collect draws it under the queue.
    private func acted(_ item: [String: Any]) {
        guard let id = item["id"] as? String, let mark = item["mark"] as? String,
              isToken(id), isToken(mark) else { return }
        change(["journal", "opened", id, mark])
    }

    // A finished session was opened: the page names it by the key the state gave that finish.
    // `python3 -m deskboard journal looked` finds the session again itself and takes it out of the lane.
    private func looked(_ key: String) {
        guard isToken(key) else { return }
        change(["journal", "looked", key])
    }

    // "Discard" or "Done" in the result sheet: the user read what an agent left for an item and closes
    // it, with nothing posted. The page names the item by the id and mark the state gave it, and
    // nothing else reaches the command line. `python3 -m deskboard journal closed` checks both again
    // and closes only a line that says a result was left.
    private func closeResult(_ item: [String: Any]) {
        guard let id = item["id"] as? String, let mark = item["mark"] as? String,
              isToken(id), isToken(mark) else { return }
        change(["journal", "closed", id, mark])
    }

    // "Hand off", "See prompt" or "See result" on an item. The page sends only the item's id, checked
    // here as a token. `python3 -m deskboard launch --item <id> --json` puts together what the sheet
    // shows (who would run, where, and the prompt) and starts nothing; `--sent` reads back what a
    // hand-off was started with, and `--result` what its agent left: a summary among the facts, and
    // the comment it drafted. The page is always answered, and only with the fields the sheet draws,
    // each of its type. The result is an agent's words: the page sets them as text.
    private func showHandOff(_ id: String, _ how: String) {
        guard isToken(id), ["--json", "--sent", "--result"].contains(how) else { return }
        launch(["--item", id, how], input: nil) { [weak self] found in
            var answer: [String: Any] = ["id": id, "status": "error", "text": ""]
            if found?["id"] as? String == id, let status = found?["status"] as? String {
                answer["status"] = status
                answer["text"] = found?["text"] as? String ?? ""
                if let title = found?["title"] as? String { answer["title"] = title }
                if let prompt = found?["prompt"] as? String { answer["prompt"] = prompt }
                if let comment = found?["comment"] as? String { answer["comment"] = comment }
                if let cut = found?["cut"] as? Bool { answer["cut"] = cut }
                // Where a comment would be posted, and what to say when it was sent before.
                if let to = found?["to"] as? String { answer["to"] = to }
                if let posted = found?["posted"] as? String { answer["posted"] = posted }
                // Which agent the hand-off starts, as one of two fixed words: the sheet names it.
                if let agent = found?["agent"] as? String, ["claude", "copilot"].contains(agent) {
                    answer["agent"] = agent
                }
                if let facts = found?["facts"] as? [[String]] { answer["facts"] = facts.filter { $0.count == 2 } }
            }
            self?.tellPage("showHandoff", answer)
        }
    }

    // "Start in Terminal" in the sheet: the only message that starts an agent. The id is a token and
    // goes on the command line; the prompt is the user's text and goes to the command's standard
    // input, never into an argument. `launch --start` finds the item again, keeps the prompt in a
    // file and opens the terminal. One start runs at a time, and the board is collected after it.
    // The sheet waits for an answer, so a start that is refused here is answered too.
    private func startHandOff(_ start: [String: Any]) {
        guard let id = start["id"] as? String, isToken(id) else { return }
        guard let prompt = start["prompt"] as? String, let text = prompt.data(using: .utf8),
              text.count <= 48_000, !handingOff else {
            let why = handingOff ? "Another hand-off is being started. Try again in a moment."
                                 : "The prompt is too long to send."
            tellPage("handoffStarted", ["id": id, "status": "error", "text": why])
            return
        }
        handingOff = true
        launch(["--item", id, "--start"], input: text) { [weak self] found in
            guard let self = self else { return }
            self.handingOff = false
            var answer: [String: Any] = ["id": id, "status": "error", "text": ""]
            if found?["id"] as? String == id, let status = found?["status"] as? String {
                answer["status"] = status
                answer["text"] = found?["text"] as? String ?? ""
            }
            self.tellPage("handoffStarted", answer)
            if self.collecting { self.collectAgain = true } else { self.refresh() }
        }
    }

    // "Post to GitHub" in the result sheet: the only message that sends anything off this Mac. The id
    // is a token and goes on the command line; the comment is the user's text, as the sheet showed it,
    // and goes to the command's standard input, never into an argument. `launch --post` finds the item
    // again, posts only for one that shows a result with a drafted comment, and posts a result's
    // comment once. It shares the one-at-a-time rule of a start, and the board is collected after it.
    // The sheet waits for an answer. When Python gave none, whether the comment went out is not known,
    // and the page is told exactly that, so it does not offer to post again.
    private func postResult(_ post: [String: Any]) {
        guard let id = post["id"] as? String, isToken(id) else { return }
        guard let words = post["text"] as? String, let text = words.data(using: .utf8),
              text.count <= 240_000, !handingOff else {
            let why = handingOff ? "Something else is being started or posted. Try again in a moment."
                                 : "The comment is too long to post."
            tellPage("resultPosted", ["id": id, "status": "error", "text": why])
            return
        }
        handingOff = true
        launch(["--item", id, "--post"], input: text) { [weak self] found in
            guard let self = self else { return }
            self.handingOff = false
            var answer: [String: Any] = ["id": id, "status": "unknown", "text": ""]
            if found?["id"] as? String == id, let status = found?["status"] as? String {
                answer["status"] = status
                answer["text"] = found?["text"] as? String ?? ""
            }
            self.tellPage("resultPosted", answer)
            if self.collecting { self.collectAgain = true } else { self.refresh() }
        }
    }

    // Runs `python3 -m deskboard launch <arguments>` with `input` on its standard input, and hands
    // the JSON object it printed (or nil) to `then` on the main queue.
    private func launch(_ arguments: [String], input: Data?, then: @escaping ([String: Any]?) -> Void) {
        let workDir = resources
        DispatchQueue.global(qos: .userInitiated).async {
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            process.arguments = ["python3", "-m", "deskboard", "launch"] + arguments
            process.currentDirectoryURL = workDir
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
            env["PYTHONDONTWRITEBYTECODE"] = "1"  // keep __pycache__ out of the app bundle
            process.environment = env
            let out = Pipe(), into = Pipe()
            process.standardOutput = out
            process.standardError = FileHandle.nullDevice
            // With nothing to send, the command reads an empty input and not the app's own.
            process.standardInput = input == nil ? FileHandle.nullDevice : into
            var data = Data()
            if (try? process.run()) != nil {
                if let input = input {
                    // If the command ended before it read its input, this write fails. Without
                    // this line the failure would arrive as a signal that ends the whole app.
                    signal(SIGPIPE, SIG_IGN)
                    try? into.fileHandleForWriting.write(contentsOf: input)
                    try? into.fileHandleForWriting.close()
                }
                data = out.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
            }
            let found = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            DispatchQueue.main.async { then(found) }
        }
    }

    // Calls one of the page's own functions with one JSON value.
    private func tellPage(_ function: String, _ value: [String: Any]) {
        guard ["showHandoff", "handoffStarted", "resultPosted"].contains(function),
              let payload = try? JSONSerialization.data(withJSONObject: value),
              let json = String(data: payload, encoding: .utf8) else { return }
        web.evaluateJavaScript("window.\(function)(\(json))", completionHandler: nil)
    }

    // Runs `python3 -m deskboard <arguments>`, then collects so the board shows the change at once.
    // Every caller above has checked each argument: fixed words and tokens only.
    private func change(_ arguments: [String]) {
        let workDir = resources
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            process.arguments = ["python3", "-m", "deskboard"] + arguments
            process.currentDirectoryURL = workDir
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
            env["PYTHONDONTWRITEBYTECODE"] = "1"  // keep __pycache__ out of the app bundle
            process.environment = env
            process.standardOutput = FileHandle.nullDevice
            process.standardError = FileHandle.nullDevice
            if (try? process.run()) != nil { process.waitUntilExit() }
            DispatchQueue.main.async {
                guard let self = self else { return }
                // A collect that started before the file changed would draw the item again.
                if self.collecting { self.collectAgain = true } else { self.refresh() }
            }
        }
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
