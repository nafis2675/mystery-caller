// Compile with swiftc -parse-as-library export_review.swift -o data/review/export
// Outputs a PNG sequence on stdout. Pipe it to ffmpeg with -framerate 24 -f image2pipe -i -.
import AppKit
import WebKit

@MainActor
final class ReviewExporter: NSObject, WKScriptMessageHandlerWithReply {
    private var view: WKWebView!
    private var window: NSWindow!
    var index = 0
    func run() {
        let settings = WKWebViewConfiguration()
        settings.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "frame")
        let rect = NSRect(x: 0, y: 0, width: 720, height: 720)
        view = WKWebView(frame: rect, configuration: settings)
        window = NSWindow(contentRect: rect, styleMask: [.borderless], backing: .buffered, defer: false)
        window.contentView = view
        window.isReleasedWhenClosed = false
        window.ignoresMouseEvents = true
        window.orderBack(nil)
        let port = ProcessInfo.processInfo.environment["MYSTERY_PORT"] ?? "17843"
        view.load(URLRequest(url: URL(string:"http://127.0.0.1:\(port)/review?capture")!))
    }
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        guard let n = message.body as? Int, n == index else { exit(2) }
        let config = WKSnapshotConfiguration()
        config.afterScreenUpdates = true
        view.takeSnapshot(with: config) { image, error in
            guard let cg = image?.cgImage(forProposedRect:nil, context:nil, hints:nil),
                  let data = NSBitmapImageRep(cgImage: cg).representation(using:.png,properties:[:]) else { exit(3) }
            FileHandle.standardOutput.write(data)
            self.index += 1
            if n % 120 == 0 { FileHandle.standardError.write(Data("Frame \(n)\n".utf8)) }
            replyHandler(true,nil)
            if self.index == 48*24 { exit(0) }
        }
    }
}
@main
struct Export {
    @MainActor static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let exporter = ReviewExporter()
        exporter.run()
        app.run()
    }
}
