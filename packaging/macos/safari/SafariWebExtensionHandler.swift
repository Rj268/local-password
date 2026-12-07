import Foundation
import SafariServices

/// Safari hands this extension's native messages (browser.runtime.sendNativeMessage in
/// background.js) to this class, inside the Local Password Mac app's Safari extension.
/// Each message is one fill request; the reply is the login the user approved in the app,
/// or an error.
@objc(SafariWebExtensionHandler)
final class SafariWebExtensionHandler: NSObject, NSExtensionRequestHandling {
    func beginRequest(with context: NSExtensionContext) {
        let item = context.inputItems.first as? NSExtensionItem
        let message = item?.userInfo?[SFExtensionMessageKey]
        // The app may wait up to two minutes for the user, so answer off the calling thread.
        DispatchQueue.global(qos: .userInitiated).async {
            let response = NSExtensionItem()
            response.userInfo = [SFExtensionMessageKey: Self.answer(message)]
            context.completeRequest(returningItems: [response], completionHandler: nil)
        }
    }

    static func answer(_ message: Any?) -> [String: Any] {
        // The same shape browser_bridge.parse_request accepts; the app checks the origin again.
        guard let request = message as? [String: Any], Set(request.keys) == ["version", "action", "origin"],
              let version = request["version"] as? NSNumber, CFGetTypeID(version) == CFNumberGetTypeID(),
              version.intValue == 1, request["action"] as? String == "fill",
              let origin = request["origin"] as? String, origin.hasPrefix("https://")
        else { return BridgeClient.failure("request_failed") }
        // The extension is sandboxed: the app group folder is the one place it shares with the app.
        guard let group = Bundle.main.object(forInfoDictionaryKey: "LocalPasswordAppGroup") as? String,
              let folder = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group)
        else { return BridgeClient.failure("app_not_running") }
        return BridgeClient(folder: folder).fill(origin: origin)
    }
}
