// JavaScript d'a-Shell reproduit sur Mac : swift moteur.swift DOSSIER. Répond aux demandes de « jsc ».
// Comme a-Shell (SceneDelegate.swift, wasm.html) : une WKWebView garde la même page d'un script à l'autre,
// et les fichiers passent par prompt(), en base64.
import AppKit
import WebKit

let folder = URL(fileURLWithPath: CommandLine.arguments[1])

final class Page: NSObject, WKUIDelegate, WKNavigationDelegate {
    let web = WKWebView(frame: .zero)
    var busy = false

    func start() {
        web.uiDelegate = self
        web.navigationDelegate = self
        web.loadHTMLString("""
            <script>const jsc = {
              readFileBase64: (path) => prompt("jsc\\nreadFileBase64\\n" + path),
              writeFileBase64: (path, content) => { const answer = prompt("jsc\\nwriteFileBase64\\n" + path + "\\n" + content); if (answer !== "0") throw new Error(answer); },
            };</script>
            """, baseURL: URL(string: "http://localhost/wasm.html"))
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        Timer.scheduledTimer(withTimeInterval: 0.01, repeats: true) { _ in self.answerNext() }
    }

    func answerNext() {
        guard !busy, let names = try? FileManager.default.contentsOfDirectory(atPath: folder.path),
              let name = names.first(where: { $0.hasSuffix(".req") }) else { return }
        busy = true
        let request = folder.appendingPathComponent(name)
        let base = request.deletingPathExtension()
        do {
            let script = try String(contentsOf: URL(fileURLWithPath: String(contentsOf: request, encoding: .utf8)), encoding: .utf8)
            try FileManager.default.removeItem(at: request)
            web.evaluateJavaScript(script) { _, error in
                let text = error.map { "jsc: Error \(($0 as NSError).userInfo)\n" } ?? ""
                try? text.write(to: base.appendingPathExtension("tmp"), atomically: true, encoding: .utf8)
                try? FileManager.default.moveItem(at: base.appendingPathExtension("tmp"), to: base.appendingPathExtension("res"))
                self.busy = false
            }
        } catch { print("moteur.swift : \(error)"); exit(1) }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let arguments = prompt.components(separatedBy: "\n")
        do {
            if arguments[1] == "readFileBase64" {
                completionHandler(try Data(contentsOf: URL(fileURLWithPath: arguments[2])).base64EncodedString())
            } else if let data = Data(base64Encoded: arguments[3], options: .ignoreUnknownCharacters) {
                try data.write(to: URL(fileURLWithPath: arguments[2]))
                completionHandler("0")
            }
        } catch { completionHandler("-1\n" + error.localizedDescription) }
    }
}

let page = Page()
NSApplication.shared.setActivationPolicy(.prohibited)
page.start()
NSApplication.shared.run()
