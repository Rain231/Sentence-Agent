import AppKit
import Foundation
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate {
    private let appURL = URL(string: "http://127.0.0.1:8000/app")!
    private let healthURL = URL(string: "http://127.0.0.1:8000/api/health")!
    private var window: NSWindow!
    private var webView: WKWebView!
    private var serverProcess: Process?
    private var startedServer = false
    private var startupError = ""
    private let logURL = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Logs/SentenceAgent/server.log")

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        setupMenu()
        createWindow()
        showStartupMessage()

        DispatchQueue.global(qos: .userInitiated).async {
            let ready = self.ensureServer()
            DispatchQueue.main.async {
                if ready {
                    self.loadApplication()
                } else {
                    self.showStartupError()
                }
            }
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        guard startedServer, let process = serverProcess, process.isRunning else {
            return
        }
        process.terminate()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationShouldHandleReopen(
        _ sender: NSApplication,
        hasVisibleWindows flag: Bool
    ) -> Bool {
        if !flag {
            window.makeKeyAndOrderFront(nil)
        }
        return true
    }

    private func setupMenu() {
        let mainMenu = NSMenu()

        let appItem = NSMenuItem()
        mainMenu.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(
            withTitle: "关于 Sentence Agent",
            action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)),
            keyEquivalent: ""
        )
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(
            withTitle: "退出 Sentence Agent",
            action: #selector(NSApplication.terminate(_:)),
            keyEquivalent: "q"
        )
        appItem.submenu = appMenu

        let viewItem = NSMenuItem()
        mainMenu.addItem(viewItem)
        let viewMenu = NSMenu(title: "视图")
        let reloadItem = NSMenuItem(
            title: "重新加载",
            action: #selector(reloadPage),
            keyEquivalent: "r"
        )
        reloadItem.target = self
        viewMenu.addItem(reloadItem)
        let homeItem = NSMenuItem(
            title: "返回应用首页",
            action: #selector(goHome),
            keyEquivalent: "h"
        )
        homeItem.target = self
        viewMenu.addItem(homeItem)
        viewItem.submenu = viewMenu

        let windowItem = NSMenuItem()
        mainMenu.addItem(windowItem)
        let windowMenu = NSMenu(title: "窗口")
        windowMenu.addItem(
            withTitle: "最小化",
            action: #selector(NSWindow.performMiniaturize(_:)),
            keyEquivalent: "m"
        )
        windowMenu.addItem(
            withTitle: "缩放",
            action: #selector(NSWindow.performZoom(_:)),
            keyEquivalent: ""
        )
        windowItem.submenu = windowMenu
        NSApp.windowsMenu = windowMenu
        NSApp.mainMenu = mainMenu
    }

    private func createWindow() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        configuration.mediaTypesRequiringUserActionForPlayback = []

        webView = WKWebView(frame: .zero, configuration: configuration)
        webView.uiDelegate = self
        webView.navigationDelegate = self

        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1280, height: 900),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Sentence Agent"
        window.minSize = NSSize(width: 900, height: 650)
        window.contentView = webView
        window.center()
        window.setFrameAutosaveName("SentenceAgentMainWindow")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func showStartupMessage() {
        let html = """
        <!doctype html>
        <html lang="zh-CN">
        <meta charset="utf-8">
        <body style="margin:0;background:#f5f7fa;color:#1f2937;
          font-family:-apple-system,'PingFang SC',sans-serif;display:grid;
          place-items:center;height:100vh">
          <div style="text-align:center">
            <div style="font-size:44px">📝</div>
            <h2 style="margin:12px 0 6px">正在启动 Sentence Agent…</h2>
            <p style="color:#6b7280">首次启动需要几秒钟</p>
          </div>
        </body>
        </html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    private func loadApplication() {
        webView.load(URLRequest(url: appURL))
    }

    private func showStartupError() {
        let detail = startupError.isEmpty
            ? "本地服务未能在预期时间内启动。"
            : startupError
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "Sentence Agent 启动失败"
        alert.informativeText = detail + "\n\n日志：" + logURL.path
        alert.addButton(withTitle: "退出")
        alert.runModal()
        NSApp.terminate(nil)
    }

    private func ensureServer() -> Bool {
        if serverIsHealthy() {
            return true
        }
        guard startServer() else {
            return false
        }
        for _ in 0..<50 {
            if serverIsHealthy() {
                return true
            }
            if let process = serverProcess, !process.isRunning {
                startupError = "本地服务进程提前退出，请检查日志。"
                return false
            }
            Thread.sleep(forTimeInterval: 0.25)
        }
        startupError = "等待本地服务启动超时。"
        return false
    }

    private func startServer() -> Bool {
        guard let executable = Bundle.main.executableURL else {
            startupError = "无法定位应用可执行文件。"
            return false
        }
        let projectRoot = executable
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        let serverDirectory = projectRoot.appendingPathComponent("Sentence_Agent")
        let startScript = serverDirectory.appendingPathComponent("start.sh")
        guard FileManager.default.isExecutableFile(atPath: startScript.path) else {
            startupError = "未找到 Sentence_Agent/start.sh。请将 SentenceAgent.app 保留在项目根目录。"
            return false
        }

        do {
            try FileManager.default.createDirectory(
                at: logURL.deletingLastPathComponent(),
                withIntermediateDirectories: true
            )
            if !FileManager.default.fileExists(atPath: logURL.path) {
                FileManager.default.createFile(atPath: logURL.path, contents: nil)
            }
            let logHandle = try FileHandle(forWritingTo: logURL)
            try logHandle.seekToEnd()

            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/bin/bash")
            process.arguments = ["-lc", "exec ./start.sh"]
            process.currentDirectoryURL = serverDirectory
            process.standardOutput = logHandle
            process.standardError = logHandle
            try process.run()
            serverProcess = process
            startedServer = true
            return true
        } catch {
            startupError = "无法启动本地服务：" + error.localizedDescription
            return false
        }
    }

    private func serverIsHealthy() -> Bool {
        let semaphore = DispatchSemaphore(value: 0)
        var healthy = false
        var request = URLRequest(url: healthURL)
        request.timeoutInterval = 1.0
        URLSession.shared.dataTask(with: request) { _, response, _ in
            if let response = response as? HTTPURLResponse {
                healthy = response.statusCode == 200
            }
            semaphore.signal()
        }.resume()
        _ = semaphore.wait(timeout: .now() + 1.5)
        return healthy
    }

    @objc private func reloadPage() {
        webView.reload()
    }

    @objc private func goHome() {
        webView.load(URLRequest(url: appURL))
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping () -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "Sentence Agent"
        alert.informativeText = message
        alert.addButton(withTitle: "好")
        if let window = window {
            alert.beginSheetModal(for: window) { _ in
                completionHandler()
            }
        } else {
            alert.runModal()
            completionHandler()
        }
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (Bool) -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "Sentence Agent"
        alert.informativeText = message
        alert.addButton(withTitle: "确定")
        alert.addButton(withTitle: "取消")
        if let window = window {
            alert.beginSheetModal(for: window) { response in
                completionHandler(response == .alertFirstButtonReturn)
            }
        } else {
            completionHandler(alert.runModal() == .alertFirstButtonReturn)
        }
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }
        if url.scheme == "about" || url.host == "127.0.0.1" || url.host == "localhost" {
            decisionHandler(.allow)
        } else {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if let title = webView.title, !title.isEmpty {
            window.title = title
        }
    }
}

let application = NSApplication.shared
let delegate = AppDelegate()
application.delegate = delegate
application.setActivationPolicy(.regular)
application.run()
